import sys
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).parents[1]/'host'))
from timing_study import plan, timing_context, groups, validate_run


def event(role,name,ms,a='0'):
    return {'role':role,'event':name,'time_ns':str(100000000000000000+ms*1000000),'a':a,'b':'0'}


class TimingStudyTests(unittest.TestCase):
    def test_matched_plan_counterbalances_order_and_never_changes_case_parameters(self):
        rows=plan();self.assertEqual(len(rows),24)
        for case in ('normal','stall-after-rearm','cpu-pressure'):
            chosen=[r for r in rows if r['case']==case]
            self.assertEqual(sum(r['collection']=='live-preview' for r in chosen),4)
            self.assertEqual(sum(chosen[i]['collection']=='live-preview' for i in range(0,8,2)),2)
            self.assertEqual(len({(r['hook'],r['rearm_ms']) for r in chosen}),1)

    def test_cleanup_overruns_are_excluded_and_missing_window_is_explicit(self):
        records=[event('runner','run_start',0),event('controller','tick',50,'50000000'),event('runner','measurement_end',100),event('plant','tick',120,'90000000')]
        result=timing_context(records)
        self.assertEqual(len(result['overruns']),1)
        self.assertFalse(timing_context(records[1:])['complete_window'])

    def test_near_simultaneous_large_peer_and_controller_only_gaps_remain_distinct(self):
        base=[event('runner','run_start',0),event('runner','measurement_end',1000),event('controller','tick',500,'50000000')]
        both=timing_context(base+[event('plant','tick',500,'42000000')])
        self.assertTrue(both['overruns'][0]['near_simultaneous_large_peer'])
        solo=timing_context(base+[event('plant','tick',500,'10000000')])
        self.assertFalse(solo['overruns'][0]['near_simultaneous_large_peer'])
        self.assertEqual(solo['overruns'][0]['at_ns'],'500000000')

    def test_failed_attempts_remain_in_group_counts_and_maxima(self):
        rows=[{'case':'normal','collection':'live-preview','acceptance':v,'report':{'verdict':v,'metrics':{'controller_max_gap_ns':gap},'checks':[{'name':'budget','verdict':v}]}} for v,gap in [('PASS','20000000'),('FAIL','51000000')]]
        group=groups(rows)['normal/live-preview']
        self.assertEqual((group['accepted'],group['runs']),(1,2))
        self.assertEqual(group['controller_max_gap_ns'],'51000000')
        self.assertEqual(group['nonpassing_checks'],{'budget:FAIL':1})
        self.assertIsNone(group['plant_max_gap_ns'])

    def test_missing_or_weakened_contract_cannot_enter_matched_comparison(self):
        case=plan()[0]
        sources={f'build/qnx-x86_64/faultlab_{name}':name for name in ('runner','sensor','controller','plant','load')}
        manifest={'live_evidence':False,'binaries':[{'file':p.rsplit('/',1)[1],'sha256':v} for p,v in sources.items()]}
        config={'timing_profile':'qnx-vm-v2','profile':'hardened','hook':'none','rearm_ms':0,'cycle_limit_ns':'40000000','period_ns':'10000000','rpc_timeout_ns':'2000000','brake_limit_ns':'50000000','stationary_limit_ns':'250000000','duration_ms':15000}
        validate_run(case,config,manifest,sources)
        with self.assertRaises(ValueError): validate_run(case,{},manifest,sources)
        with self.assertRaises(ValueError): validate_run(case,dict(config,cycle_limit_ns='60000000'),manifest,sources)
        with self.assertRaises(ValueError): validate_run(case,config,dict(manifest,live_evidence=True),sources)
        with self.assertRaises(ValueError): validate_run(case,config,dict(manifest,binaries=[]),sources)


if __name__=='__main__': unittest.main()
