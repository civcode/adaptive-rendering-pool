"""Sequential, budgeted native campaign. Run with the isolated installed Python.

All artifacts are local to --archive. No hardware subprocess is force-killed.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

# OpenMP can bind the importing Python process during Pillow import. Clear inherited
# binding before importing it, rather than only when launching the child.
for key in ('OMP_PLACES', 'GOMP_CPU_AFFINITY', 'KMP_AFFINITY', 'KMP_HW_SUBSET'):
    os.environ.pop(key, None)
os.environ.update(OPENBLAS_NUM_THREADS='1', OMP_PROC_BIND='false')
inherited_affinity = os.sched_getaffinity(0)
from PIL import Image, ImageStat
if os.sched_getaffinity(0) != inherited_affinity:
    raise RuntimeError('unexpected affinity change during Pillow import')
from analysis import ORDER, assignments, batch_stats, can_start, frames, policies, summarize
from arp.render_pool_host import SafetyWatch

ROOT = Path(__file__).resolve().parents[2]
REF = (ROOT.parent / 'visual-odometry-showcase/out/handoff-0008/science-park-1-exterior-animated.blend').resolve()
REF_SHA = '953ae74aec6d8a25291429b51d7aed464cc2eb2bd67ee7423cad360173e744fb'
DEVICES = {'0000:03:00.0', '0000:04:00.0', '0000:07:00.0'}


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def save(path, data):
    Path(path).write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')


def run(command, path, env):
    with Path(path).open('w') as log:
        start = time.monotonic()
        p = subprocess.Popen(command, cwd=Path(path).parent, env=env, stdout=log, stderr=subprocess.STDOUT)
        interrupted = []
        def stop(sig, _):
            interrupted.append(sig)
            if p.poll() is None:
                p.send_signal(signal.SIGINT)
        previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGINT, signal.SIGTERM)}
        try:
            code = p.wait()
        finally:
            for sig, old in previous.items():
                signal.signal(sig, old)
        if interrupted:
            raise KeyboardInterrupt('interrupt sent cooperatively to owned supervisor; it exited')
        return code, time.monotonic()-start


def safety(start, archive):
    # Same kernel patterns as the runtime guard, plus its critical-temperature alarms.
    p = subprocess.run(['journalctl', '-k', '--since', '@%d' % start, '--no-pager', '-o', 'cat'],
                       capture_output=True, text=True)
    if p.returncode or 'permission' in p.stderr.lower():
        with (archive/'safety-warnings.log').open('a') as f:
            f.write('journal unavailable: ' + p.stderr + '\n')
    for line in p.stdout.splitlines():
        if SafetyWatch.fault.search(line):
            raise RuntimeError('SAFETY STOP: kernel fault: ' + line)
    for bdf in DEVICES:
        for alarm in (Path('/sys/bus/pci/devices')/bdf/'hwmon').glob('hwmon*/temp*_crit_alarm'):
            if alarm.read_text().strip() == '1':
                raise RuntimeError('SAFETY STOP: critical temperature alarm')


def capture_inventory(archive, tag):
    with (archive/('inventory-'+tag+'.log')).open('w') as f:
        f.write('time '+datetime.now(timezone.utc).isoformat()+'\n')
        f.write('loadavg '+Path('/proc/loadavg').read_text())
        f.write('cpu allowed '+next(x for x in Path('/proc/self/status').read_text().splitlines() if x.startswith('Cpus_allowed_list:'))+'\n')
        for cmd in (['lspci','-Dnn'], ['amd-smi','list','-e'], ['amd-smi','metric','--mem-usage','--json'],
                    ['nvidia-smi','--query-gpu=name,pci.bus_id,memory.total,memory.free,utilization.gpu,temperature.gpu','--format=csv'],
                    ['nvidia-smi','--query-compute-apps=pid,process_name,used_memory','--format=csv']):
            p=subprocess.run(cmd,capture_output=True,text=True)
            f.write('\n'+repr(cmd)+'\n'+p.stdout+p.stderr+'\nexit '+str(p.returncode)+'\n')


def check_policy(p):
    assert p['policy_version'] == 5
    assert {d['bdf'] for d in p['devices'] if d['enabled']} == DEVICES
    assert [(d['vendor'],d['backend'],d['min_free_mib']) for d in p['devices'] if d['bdf'] in DEVICES] == [('amd','HIP',512),('nvidia','OPTIX',512),('amd','HIP',512)]
    a=p['arp']; s=p['scheduling']
    for k,v in {'threads_per_worker':6,'max_workers_per_gpu':3,'cpu_admission_threshold_percent':80,'worker_scale_up_delay_seconds':5,'worker_scale_down_delay_seconds':3,'gpu_recovery_cooldown_seconds':30,'gpu_vram_reserve_bytes':536870912,'worker_vram_estimate_bytes':0,'min_host_available_ram_mib':4096}.items(): assert a[k] == v, k
    for k,v in {'max_frames_per_batch':4,'target_batch_seconds':2,'supervisor_poll_interval_seconds':0.1,'device_poll_interval_seconds':2,'feedback_interval_seconds':2,'slot_relaunch_delay_seconds':2,'cooperative_stop_grace_seconds':150}.items(): assert s[k] == v, k


def verify_output(root, workload, scene_hash, policy_hash, job_hash, log):
    m=json.loads((root/'manifest.json').read_text()); identity=json.loads((root/'render-identity.json').read_text())
    expected=frames(workload); width,height=(640,360) if workload=='W1' else (1280,720)
    assert m['schema']=='arp-3' and m['complete'] and m['completed']==len(expected) and not m['stop'] and not m['failures'] and not m['exhausted']
    fs=m['frames']; assert sorted(f['frame_id'] for f in fs)==expected and len(fs)==len(expected)
    hashes=[]
    for f in fs:
        assert f['decode_ok'] and f['status']=='rendered' and f['width']==width and f['height']==height
        h=digest(f['path']); assert h==f['sha256']; hashes.append(h)
        with Image.open(f['path']) as image:
            image.load(); assert image.size==(width,height) and max(ImageStat.Stat(image.convert('RGB')).stddev)>1
    assert len(set(hashes))==len(expected)
    files=identity['files']
    for f in files: assert digest(f['path'])==f['sha256'], 'changed fingerprint: '+f['path']
    indexed={f['path']:f['sha256'] for f in files}
    settings=identity['settings']; assert indexed[settings['scene']]==scene_hash and indexed[settings['policy_path']]==policy_hash
    assert indexed[settings['job_config']['path']]==job_hash
    disc=settings['asset_discovery']; dependencies=set(disc['discovered'])
    if workload=='W2':
        assert len(dependencies)==370 and len({indexed[p] for p in dependencies})==331
    else: assert len(dependencies)==1
    assert settings['persistent_data']=='on' and settings['fps']==30 and settings['samples']==(8 if workload=='W1' else 16)
    admission=m['worker_admission']; events=admission['events']; spawns=[e for e in events if e['action']=='spawn']; exits=[e for e in events if e['action']=='exit']
    assert len(spawns)==len(exits) and all(e['returncode']==0 for e in exits) and not admission['unconfirmed_releases']
    for e in spawns:
        assert not Path('/proc',str(e['pid'])).exists(), 'owned PID still exists'
    batches=assignments(log.read_text()); assigned=[x for _,ids in batches for x in ids]
    result=dict(frames=len(fs), frame_devices=dict(Counter(f['bdf']+'/'+f['backend'] for f in fs)),
                assignments=batch_stats(batches,len(fs)), assigned_frames=len(assigned), reassignments=len(assigned)-len(set(assigned)),
                peak_workers=admission['peak_workers'], mean_host_cpu_percent=m['mean_host_cpu_percent'],
                mean_gpu_percent=m['mean_whole_gpu_percent'], min_free_vram_bytes=admission['min_free_vram_bytes'],
                sampled_worker_peak_bytes=admission['observed_worker_peak_bytes'], cpu_gate=admission['cpu_admission'],
                refusals=admission['capacity_refusals'], restarts=sum(m['worker_restarts'].values()), owned_processes=len(spawns))
    assert set(f['bdf'] for f in fs)<=DEVICES
    return result


def main():
    p=argparse.ArgumentParser(); p.add_argument('--archive',required=True); p.add_argument('--arp',required=True); p.add_argument('--blender',required=True); p.add_argument('--budget',type=int,default=1800); p.add_argument('--skip-w1',type=int,default=0); p.add_argument('--reuse-scene'); args=p.parse_args()
    archive=Path(args.archive).resolve(); archive.mkdir(parents=True,exist_ok=True)
    start=time.monotonic(); epoch=int(time.time()); records=[]
    save(archive/'campaign-start.json',{'utc':datetime.now(timezone.utc).isoformat(),'budget_seconds':args.budget})
    env=os.environ.copy()
    for k in ('PYTHONPATH','OMP_PLACES','GOMP_CPU_AFFINITY','KMP_AFFINITY','KMP_HW_SUBSET'): env.pop(k,None)
    env.update(OPENBLAS_NUM_THREADS='1',OMP_PROC_BIND='false')
    def remaining(): return args.budget-(time.monotonic()-start)
    def command(cmd,name):
        code,elapsed=run(cmd,archive/name,env)
        if code: raise RuntimeError(f'{name} exited {code}')
        return elapsed
    try:
        safety(epoch-300,archive); capture_inventory(archive,'start')
        # A local installed package must be byte-identical to the validated source.
        import arp
        package=Path(arp.__file__).parent
        tracked=subprocess.run(['git','ls-tree','-r','--name-only','86d2115f7171248d859fb779e31d527ea16e2ab6','--','arp'],cwd=ROOT,capture_output=True,text=True,check=True).stdout.splitlines()
        for name in tracked:
            blob=subprocess.run(['git','show','86d2115f7171248d859fb779e31d527ea16e2ab6:'+name],cwd=ROOT,capture_output=True,check=True).stdout
            assert (package/Path(name).name).read_bytes()==blob, 'installed source mismatch: '+name
        save(archive/'package-check.json',{'installed_files':len(tracked),'revision':'86d2115f7171248d859fb779e31d527ea16e2ab6','wheel_sha256':digest(ROOT/'out/handoff-0001/wheels-final/adaptive_rendering_pool-0.1.0.dev0-py3-none-any.whl')})
        source=json.loads((ROOT/'out/handoff-0001/reviewed-policy.json').read_text()); check_policy(source); a,b=policies(source)
        for name,policy in [('A',a),('B',b)]: save(archive/('policy-'+name+'.json'),policy)
        if args.reuse_scene:
            scene=Path(args.reuse_scene).resolve(strict=True)
        else:
            command([args.blender,'-b','--factory-startup','--disable-autoexec','--python',str(ROOT/'experiments/batch_scheduling/generate_scene.py'),'--',str(archive/'scene')],'generator.log')
            scene=archive/'scene/generic.blend'
        safety(epoch,archive)
        assert REF.is_file() and digest(REF)==REF_SHA
        # Direct Cycles enumeration confirms backend/device identities; no scene or pool.
        expr="import bpy; p=bpy.context.preferences.addons['cycles'].preferences; [(setattr(p,'compute_device_type',t),p.get_devices(),print('ARP_ENUM',t,[(d.name,d.type,d.id) for d in p.devices])) for t in ('HIP','OPTIX')]"
        command([args.blender,'-b','--factory-startup','--disable-autoexec','--python-expr',expr],'cycles.log')
        cyc=(archive/'cycles.log').read_text(); assert all(x in cyc for x in ('HIP_AMD Radeon AI PRO R9700_0000:03:00','HIP_AMD Radeon AI PRO R9700_0000:07:00','CUDA_NVIDIA GeForce RTX 4070 Ti SUPER_0000:04:00_OptiX'))
        safety(epoch,archive)
        scene_hashes={'W1':digest(scene),'W2':digest(REF)}
        # Dry runs establish eligibility and full reference inventory before trials.
        for w in ('W1','W2'):
            job={'schema_version':1,'scene':str(scene if w=='W1' else REF),'output_dir':str(archive/('dry-'+w+'-output')),'frames':','.join(map(str,frames(w))),'width':640 if w=='W1' else 1280,'height':360 if w=='W1' else 720,'samples':8 if w=='W1' else 16,'denoise':'on','output_fps':30}
            save(archive/('dry-'+w+'.json'),job)
            command([args.arp,'--config',str(archive/'policy-A.json'),'--job-config',str(archive/('dry-'+w+'.json')),'--dry-run'],'dry-'+w+'.log')
            dry=json.loads((archive/('dry-'+w+'.log')).read_text()); assert set(dry['gpu_candidates'])==DEVICES and not dry['unavailable_gpus']; assert dry['asset_discovery']['discovered_files']==(1 if w=='W1' else 370)
        # Verify distinct dependency content before any reference trial, using the installed scanner.
        from arp.arp_inputs import inspect_scene
        inv=inspect_scene(args.blender, REF); paths={str(Path(x).resolve()) for x in inv['paths']}; assert len(paths)==370 and len({digest(x) for x in paths})==331
        save(archive/'reference-inventory.json',{'paths':sorted(paths),'sha256':{x:digest(x) for x in sorted(paths)}})
        for w in ('W1','W2'):
            for index,variant in enumerate(ORDER):
                if w == 'W1' and index < args.skip_w1:
                    continue
                previous = [r['wall_seconds'] + r.get('verification_seconds', 0) for r in records if r['workload'] == w and r.get('valid')]
                estimate=max([130 if w=='W1' else 180] + [v*1.25 for v in previous])
                # Before a W1 pair reserve enough time for at least one W2 pair.
                reserve=510 if w=='W1' and index%2==0 else 90
                left=remaining()
                if not can_start(left,estimate,reserve):
                    print('budget skip',w,index+1,'remaining',round(left,1),flush=True); break
                safety(epoch,archive); capture_inventory(archive,f'{w}-{index+1:02d}-before')
                name=f'{w}-{index+1:02d}-{variant}'; out=archive/(name+'-output'); assert not out.exists()
                job={'schema_version':1,'scene':str(scene if w=='W1' else REF),'output_dir':str(out),'frames':','.join(map(str,frames(w))),'width':640 if w=='W1' else 1280,'height':360 if w=='W1' else 720,'samples':8 if w=='W1' else 16,'denoise':'on','output_fps':30}
                jobpath=archive/(name+'-job.json'); save(jobpath,job); policy=archive/('policy-'+variant+'.json'); ph=digest(policy); jh=digest(jobpath)
                rec=dict(workload=w,variant=variant,order=index+1,pair=index//2+1,budget_remaining_before=left,valid=False)
                records.append(rec); save(archive/'records.json',records)
                print('START',name,'elapsed',round(time.monotonic()-start,1),'remaining',round(left,1),flush=True)
                code,wall=run([args.arp,'--config',str(policy),'--job-config',str(jobpath)],archive/(name+'.log'),env); rec.update(exit_code=code,wall_seconds=wall)
                safety(epoch,archive)
                if code: raise RuntimeError(f'{name}: process exited {code}; stopping without retry')
                t=time.monotonic()
                try:
                    rec.update(verify_output(out,w,scene_hashes[w],ph,jh,archive/(name+'.log')))
                    rec['valid']=True; rec['fps']=rec['frames']/wall
                except Exception as exc:
                    rec['error']=str(exc); raise
                finally:
                    rec['verification_seconds']=time.monotonic()-t; save(archive/'records.json',records)
                print('END',name,'wall',round(wall,2),'fps',round(rec['fps'],3),'verify',round(rec['verification_seconds'],1),flush=True)
                capture_inventory(archive,name+'-after'); safety(epoch,archive)
        safety(epoch,archive)
        status='complete'
    except BaseException as exc:
        status='stopped'; print('STOP',repr(exc),flush=True)
        save(archive/'stop.json',{'error':repr(exc)})
    elapsed=time.monotonic()-start
    save(archive/'results.json',{'status':status,'elapsed_seconds':elapsed,'budget_seconds':args.budget,'records':records,'summary':summarize(records)})
    print('FINISH',status,'elapsed',round(elapsed,1),'remaining',round(args.budget-elapsed,1),'trials',len(records),flush=True)
    return 0 if status=='complete' else 1


if __name__=='__main__':
    sys.exit(main())
