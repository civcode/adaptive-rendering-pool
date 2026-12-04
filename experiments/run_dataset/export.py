#!/usr/bin/env python3
"""Export only non-host-specific aggregates from a local 0025 SQLite dataset.
Usage: export.py ARCHIVE OUTPUT_DIR
No SQLite database, JSON records, machine paths or raw logs are copied.
"""
import csv,json,sqlite3,sys
from pathlib import Path
root=Path(sys.argv[1]);out=Path(sys.argv[2]);out.mkdir(parents=True,exist_ok=True)
con=sqlite3.connect(root/'dataset/dataset.sqlite');con.row_factory=sqlite3.Row
labels={}
for label in ('D1','D2','R1','R2','R3'):
    m=json.loads((root/f'run-{label}/render/manifest.json').read_text())
    p=Path(m['run_dataset']['path']);p=p if p.is_absolute() else Path.cwd()/p
    labels[json.loads(p.read_text())['run_id']]=label

def export(name,sql):
    rows=[dict(x) for x in con.execute(sql)]
    for r in rows:r['run']=labels[r['run_id']]
    fields=['run']+[k for k in rows[0] if k!='run']
    with (out/name).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields,lineterminator='\n');w.writeheader();w.writerows(rows)
export('runs.csv','''select run_id,complete,frames,scan_status,scan_seconds,scan_peak_rss_bytes,
 setting__width,setting__height,setting__samples,profile__lookup,profile__seeded,profile__reconverge,
 profile__reconverge_reason,throughput__wall_seconds,throughput__fps_render_phase,
 resources__mean_host_cpu_percent,guards__cpu_round_deferrals,f__geometry__objects,
 f__geometry__unique_triangles,f__images__count,f__images__decoded_bytes from runs order by created''')
export('gpus.csv','''select g.run_id,g.bdf,g.final_workers,g.state,g.ceiling,g.seed,g.steady_fps,
 g.peak_vram_per_worker_bytes,g.probe_fps,g.probe_power_w,g.probe_util_percent
 from gpus g join runs r using(run_id) order by r.created,g.bdf''')
export('scaling.csv','''select s.run_id,s.bdf,s.workers_before,s.action,s.signal,s.rise,
 s.fps_before,s.fps_after,s.fps_rise,s.fps_sigma,s.power_before,s.power_after,s.power_rise,s.power_sigma,
 s.utilization_before,s.utilization_after,s.utilization_rise,s.utilization_sigma
 from scaling s join runs r using(run_id) order by r.created,s.rowid''')
for label in ('small','large'):
    scan=json.loads((root/'scans'/f'{label}.json').read_text()); features=scan['scan']['features'];geom=features['geometry'];images=features['images'];render=features['render'];files=features['files']
    row={'scene':label,'status':scan['status'],'seconds':scan['seconds'],'peak_rss_bytes':scan['peak_rss_bytes'],'errors':json.dumps(scan['scan']['errors'],sort_keys=True),'objects':geom['objects'],'triangles':geom['unique_triangles'],'images':images['count'],'pixels':images['pixels'],'decoded_bytes':images['decoded_bytes'],'image_file_bytes':files['images_file_bytes'],'scene_width':render['resolution_x'],'scene_height':render['resolution_y'],'scene_samples':render['samples'],'frame_start':render['frame_start'],'frame_end':render['frame_end']}
    for k,v in scan['scan']['group_seconds'].items():row['group_'+k+'_seconds']=v
    with (out/(label+'-s0.csv')).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=row.keys(),lineterminator='\n');w.writeheader();w.writerow(row)
