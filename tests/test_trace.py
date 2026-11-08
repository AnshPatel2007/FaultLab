"""Trace evidence must never turn missing or mismatched records into a pass."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).parents[1]/'host'))
from trace_correlate import correlate, parse, render


def fixture(hook='after'):
    config = dict(diagnostic_trace=True,profile='hardened',hook=hook)
    capture = dict(diagnostic_only=True,logger_exit_code=0,forced_cleanup=False,seconds_limit=3,bytes_limit=1048576)
    events, lines = [], ['TRACE_CYCLES_PER_SEC:: 1000000000',
        'TRACE_FILE_NAME:: /data/home/root/faultlab/runs/test/diagnostic.kev']
    def record(cycles,cpu,kind,event,args=''):
        return f'cycles:0x{cycles:016x} CPU:{cpu:02d} {kind} :{event} {args}'
    for cpu in (0,1):
        lines += [record(0,cpu,'CONTROL','TIME','msb:0x2 lsb(offset):0x0'),
                  record(0,cpu,'CONTROL','BUFFER','sequence = 1, num_events = 10')]
    pids = dict(runner=100,sensor=101,controller=102,plant=103)
    for role in ('sensor','controller','plant'):
        events.append(dict(run_id='test',role=role,generation=1,sequence=1,time_ns='1',event='ready',a=str(pids[role]),b='0'))
    names = [('runner','fault_requested',1000),('sensor','hook_'+hook,2000),
             ('controller','fault_detected',5000),('plant','brake_applied',7000),('plant','stationary',9000)]
    for i,(role,name,stamp) in enumerate(names):
        events.append(dict(run_id='test',role=role,generation=1,sequence=i+2,time_ns=str(stamp),event=name,
                           a='1' if name=='fault_detected' else '0',b='260' if name=='fault_detected' else '0'))
        if i==1 and hook=='after': lines.append(record(1500,1,'THREAD','THREPLY','pid:102 tid:1'))
        marker=f'FL1|{role}|1|{i+2}|{stamp}|{name}|{pids[role]}|98765'
        lines.append(record(stamp,i%2,'USREVENT','EVENT:777',f'STR:"{marker}"'))
        if i==1 and hook=='before': lines.append(record(2500,1,'THREAD','THSEND','pid:102 tid:1'))
    return [config,dict(runner_pid=100),events,'\n'.join(lines),capture,10000,'test']


class TraceTests(unittest.TestCase):
    def test_real_event_identities_and_blocking_boundaries_for_both_hooks(self):
        for hook in ('before','after'):
            report=correlate(*fixture(hook))
            self.assertEqual(report['verdict'],'PASS')
            self.assertTrue(report['diagnostic_only'])
            self.assertEqual(int(report['timeline'][0]['trace_cycles']), (2<<32)+1000)
            self.assertEqual(report['timeline'][-1]['delta_difference_ns'],'0')

    def test_missing_markers_and_duplicate_markers_are_inconclusive(self):
        for transform in (lambda lines:[l for l in lines if '|stationary|' not in l],
                          lambda lines:lines+[next(l for l in lines if '|stationary|' in l)]):
            args=fixture();args[3]='\n'.join(transform(args[3].splitlines()))
            self.assertEqual(correlate(*args)['verdict'],'INCONCLUSIVE')

    def test_wrong_pid_generation_clock_token_or_run_are_inconclusive(self):
        changes=[('|sensor|1|','|sensor|2|'),('|101|98765','|999|98765'),
                 ('|102|98765','|102|55555'),('|2000|hook_after','|2001|hook_after'),
                 ('/runs/test/','/runs/other/')]
        for old,new in changes:
            args=fixture();args[3]=args[3].replace(old,new)
            self.assertEqual(correlate(*args)['verdict'],'INCONCLUSIVE',(old,new))

    def test_missing_or_wrong_controller_state_and_timeout_are_inconclusive(self):
        for old,new in [('THREPLY','THSEND'),('pid:102 tid:1','pid:999 tid:1'),('pid:102 tid:1','pid:102 tid:2')]:
            args=fixture();args[3]=args[3].replace(old,new)
            self.assertEqual(correlate(*args)['verdict'],'INCONCLUSIVE')
        args=fixture();next(e for e in args[2] if e['event']=='fault_detected')['b']='5'
        self.assertEqual(correlate(*args)['verdict'],'INCONCLUSIVE')

    def test_blocking_state_must_be_on_correct_side_of_sensor_hook(self):
        args=fixture('before');args[3]=args[3].replace('00000000000009c4','00000000000005dc')
        lines=args[3].splitlines();block=next(l for l in lines if 'THSEND' in l)
        lines.remove(block);lines.insert(next(i for i,l in enumerate(lines) if '|hook_before|' in l),block)
        args[3]='\n'.join(lines)
        self.assertEqual(correlate(*args)['verdict'],'INCONCLUSIVE')

    def test_large_cross_cpu_clock_disagreement_is_inconclusive(self):
        args=fixture();args[3]=args[3].replace('msb:0x2 lsb(offset):0x0','msb:0x3 lsb(offset):0x0',1)
        self.assertEqual(correlate(*args)['verdict'],'INCONCLUSIVE')

    def test_missing_anchor_buffer_gap_and_reverse_clock_are_rejected(self):
        text=fixture()[3]
        for damaged in [text.replace('CONTROL :TIME','CONTROL :OTHER'),
                        text+'\ncycles:0x0000000000002329 CPU:00 CONTROL :BUFFER sequence = 3, num_events = 2',
                        text+'\ncycles:0x0000000000000001 CPU:00 THREAD :THREADY pid:102 tid:1']:
            with self.assertRaises(ValueError): parse(damaged)

    def test_low_word_rollover_reconstructs_full_cycles(self):
        text='TRACE_CYCLES_PER_SEC:: 1000000000\n'
        text+='cycles:0x00000000fffffff0 CPU:00 CONTROL :TIME msb:0x2\n'
        text+='cycles:0x0000000000000010 CPU:00 CONTROL :TIME msb:0x3\n'
        records=parse(text)[1]
        self.assertEqual(records[1]['cycles']-records[0]['cycles'],32)

    def test_failed_forced_or_full_capture_is_inconclusive(self):
        for change in [dict(logger_exit_code=1),dict(forced_cleanup=True),dict(seconds_limit=0)]:
            args=fixture();args[4].update(change)
            self.assertEqual(correlate(*args)['verdict'],'INCONCLUSIVE')
        args=fixture();args[5]=1048576
        self.assertEqual(correlate(*args)['verdict'],'INCONCLUSIVE')

    def test_non_diagnostic_configuration_is_not_qualified(self):
        args=fixture();args[0]['diagnostic_trace']=False
        self.assertEqual(correlate(*args)['verdict'],'INCONCLUSIVE')

    def test_malformed_or_wrong_event_marker_is_rejected(self):
        for replacement in ['EVENT:778','OTHER:777']:
            with self.assertRaises(ValueError): parse(fixture()[3].replace('EVENT:777',replacement))

    def test_html_escapes_untrusted_run_and_diagnostic_text(self):
        report=correlate(*fixture());report['run_id']='<script>alert(1)</script>'
        page=render(report)
        self.assertNotIn('<script>',page)
        self.assertIn('&lt;script&gt;',page)


if __name__=='__main__': unittest.main()
