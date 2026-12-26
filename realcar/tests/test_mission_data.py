import copy
import importlib.util
import tempfile
import unittest
import subprocess
import sys
import os
from pathlib import Path
import yaml
ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('mission_data', ROOT / 'realcar/mission_data.py')
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

class MissionDataTests(unittest.TestCase):
    def setUp(self):
        self.cm = m.Costmap(3, 1, 0.05, (0, 0, 0), [254,205,0])
        self.data = yaml.safe_load((ROOT/'realcar/waypoints.yaml').read_text())
    def test_map_image_reference(self):
        for name in ('realcar_map','realcar_map_clean'):
            cm, _ = m.load_map(ROOT/f'realcar/maps/{name}.yaml')
            self.assertGreater(cm.width, 0)
    def test_unknown_obstacle_and_boundary_rejected(self):
        m.check_point(self.cm, .01, .01)
        for x in (.06,.11,-.01,.16):
            with self.assertRaises(ValueError): m.check_point(self.cm,x,.01)
    def test_unmeasured_rejected(self):
        with self.assertRaises(ValueError): m.validate(self.data,self.cm)
    def test_measured_and_invalid(self):
        for w in self.data['waypoints']:
            w.update(calibrated=True,pose=dict(x=.01,y=.01,yaw=0.0))
        m.validate(self.data,self.cm)
        self.data['waypoints'][0]['pose']['yaw']=float('nan')
        with self.assertRaises(ValueError): m.validate(self.data,self.cm)
    def test_crop_two_meters_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'map.pgm'
            # 主地图 0.03m/格（2.0/0.03 非整数），2m 裁剪用 0.05 重采样版 realcar_map_005.pgm
            command=[sys.executable,str(ROOT/'realcar/crop_map.py'),'--map',str(ROOT/'realcar/maps/realcar_map_005.pgm'),'--out',str(out),'--center','0','0','--size','2.0']
            subprocess.run(command,check=True,capture_output=True)
            cm,_=m.load_map(out.with_suffix('.yaml'))
            self.assertEqual((cm.width,cm.height),(40,40))
            self.assertEqual(cm.domain(),(-1.0,1.0,-1.0,1.0))
            before=out.read_bytes()
            self.assertNotEqual(subprocess.run(command,capture_output=True).returncode,0)
            self.assertEqual(before,out.read_bytes())
    def test_planner_uses_selected_waypoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'waypoints.yaml'
            self.data['waypoints'][0]['pose']={'x':1.25,'y':0.5,'yaw':0.2}
            path.write_text(yaml.safe_dump(self.data))
            env=dict(os.environ,WAYPOINTS_PATH=str(path),PYTHONPATH=str(ROOT/'lab7'))
            result=subprocess.run([sys.executable,'-c',"import tools; assert tools.WAYPOINTS[0]['pose']['x']==1.25"],env=env,capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr)
            env['WAYPOINTS_PATH']=str(path)+'missing'
            self.assertNotEqual(subprocess.run([sys.executable,'-c','import tools'],env=env,capture_output=True).returncode,0)
    def test_nav2_topic_contract(self):
        p=yaml.safe_load((ROOT/'realcar/nav2_params_realcar.yaml').read_text())
        self.assertFalse(p['amcl']['ros__parameters']['set_initial_pose'])
        for key in ('local_costmap','global_costmap'):
            c=p[key][key]['ros__parameters']
            self.assertEqual(c['static_layer']['map_topic'],'/map')
            self.assertEqual(c['obstacle_layer']['scan']['topic'],'/scan_ros')
        self.assertFalse(p['planner_server']['ros__parameters']['GridBased']['allow_unknown'])

if __name__=='__main__': unittest.main()
