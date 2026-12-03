# Denoising device and a dedicated HIP runtime

## Denoising device

Cycles' OpenImageDenoise (OIDN) runs on the CPU unless the scene asks for GPU
denoising (`scene.cycles.denoising_use_gpu`) and Blender can load OIDN for the render
device. CPU denoising costs several CPU cores per worker; on small, low-sample frames
it can dominate the frame time (reports 0005–0006).

`--denoise-device` (job JSON `denoise_device`, policy `render.denoise_device`):

| Value | Effect in each worker |
|:---|:---|
| `scene` (default) | keep the `.blend` setting |
| `gpu` | request OIDN on the worker's render GPU |
| `cpu` | force OIDN on the CPU |

`gpu` is a request. If Blender cannot load OIDN for that GPU, it denoises on the CPU
without an error. Each worker therefore writes `runtime.json` after its first frame
(requested settings, resulting Cycles properties, and mapped GPU runtime and OIDN
libraries), and the manifest collects these under `worker_runtime`. A mapped
`libOpenImageDenoise_device_hip` / `_cuda` module only shows that it was loaded; it
does not prove which device denoised the frame. Cycles can load a module while CPU
denoising is selected. Use Cycles debug output or other device-level evidence to
confirm execution. `--denoise` (`scene|on|off`) still decides whether denoising runs
at all.

## Why HIP GPU denoising needs a dedicated runtime (Blender 4.5.17)

Blender 4.5.17 bundles OIDN 2.3.3. Its HIP device module is linked against
`libamdhip64.so.6` (ROCm 6.x). On a system with only a newer HIP runtime (for example
ROCm 10.1, `libamdhip64.so.7`) the module cannot load, OIDN reports the HIP devices as
unsupported, and Blender silently denoises on the CPU (report 0008). Cycles itself still
renders on HIP because it loads the HIP runtime separately.

`arp.hip_runtime_library_dir` (policy only, absolute path) points HIP workers at a
separate HIP runtime directory. ARP prepends it to `LD_LIBRARY_PATH` of HIP workers only:
the supervisor, NVIDIA workers and every other process keep their environment. The
directory must contain the unversioned `libamdhip64.so` link (which Cycles loads), so
Cycles and OIDN in the worker use one consistent runtime. The resolved `libamdhip64` and
`libhsa-runtime64` files become part of the render input fingerprint.

## Installing a dormant ROCm 6.4.4 HIP runtime (Ubuntu 24.04)

The packages are unpacked, not installed: no package scripts run, apt does not know
them, and neither `/opt/rocm`, `/etc/ld.so.conf.d` nor the loader cache changes. Nothing
uses the runtime unless a process is started with `LD_LIBRARY_PATH` pointing at it.
ROCm 6.4.1+ supports the Radeon AI PRO R9700 (gfx1201).

```sh
. /etc/os-release; echo "$VERSION_CODENAME"           # jammy or noble; newer: try noble
mkdir -p ~/hip6-check && cd ~/hip6-check
{ ls -l /opt/rocm; ls /etc/ld.so.conf.d; ldconfig -p | grep -E 'amdhip|hsa-runtime'; } > before.txt

V=6.4.4; C=noble
BASE=https://repo.radeon.com/rocm/apt/$V
curl -fsSL "$BASE/dists/$C/main/binary-amd64/Packages.gz" | gunzip > Packages
for p in hip-runtime-amd hsa-rocr comgr rocprofiler-register rocm-core; do
  f=$(awk -v p="$p" '$1=="Package:"{m=($2==p)} m&&$1=="Filename:"{print $2; exit}' Packages)
  s=$(awk -v p="$p" '$1=="Package:"{m=($2==p)} m&&$1=="SHA256:"{print $2; exit}' Packages)
  curl -fLO "$BASE/$f" && echo "$s  $(basename "$f")" | sha256sum -c -
done

sudo mkdir -p /opt/arp-hip-6.4.4
for d in *.deb; do sudo dpkg-deb -x "$d" /opt/arp-hip-6.4.4; done
HIP6=$(dirname "$(find /opt/arp-hip-6.4.4 -name 'libamdhip64.so.6' | head -1)"); echo "$HIP6"

# Works when linked explicitly (no "not found"):
B=$(dirname "$(readlink -f "$(which blender)")")
LD_LIBRARY_PATH="$HIP6" ldd "$B"/lib/libOpenImageDenoise_device_hip.so.2.3.3 | grep -E 'amdhip|not found'
# Stays dormant otherwise:
{ ls -l /opt/rocm; ls /etc/ld.so.conf.d; ldconfig -p | grep -E 'amdhip|hsa-runtime'; } > after.txt
diff before.txt after.txt && echo "system unchanged"
```

Then set `"hip_runtime_library_dir": "<value of $HIP6>"` in the `arp` section of the
reviewed local policy (for example `/opt/arp-hip-6.4.4/opt/rocm-6.4.4/lib`). Remove the
runtime with `sudo rm -rf /opt/arp-hip-6.4.4` and the policy key.

A ROCm 6.x user-space runtime on a newer kernel driver is a combination AMD does not
document; validate it natively before relying on it.
