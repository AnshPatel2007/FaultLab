chmod 700 /data/home/root/faultlab/deploy/adapter-boundary-bug-20261125T012715Z/faultlab_ipc_check /data/home/root/faultlab/deploy/adapter-boundary-bug-20261125T012715Z/faultlab_ipc_server
/data/home/root/faultlab/deploy/adapter-boundary-bug-20261125T012715Z/faultlab_ipc_check /data/home/root/faultlab/deploy/adapter-boundary-bug-20261125T012715Z/faultlab_ipc_server 3 adapter-boundary-bug-20261125T012715Z temperature-alarm-v1 > /data/home/root/faultlab/runs/adapter-boundary-bug-20261125T012715Z/events.jsonl 2> /data/home/root/faultlab/runs/adapter-boundary-bug-20261125T012715Z/runner.log
code=$?; state=ERROR; if [ "$code" -le 1 ]; then state=COMPLETE; fi
printf '{"schema_version":1,"state":"%s","exit_code":%s}\n' "$state" "$code" > /data/home/root/faultlab/runs/adapter-boundary-bug-20261125T012715Z/status.tmp
mv /data/home/root/faultlab/runs/adapter-boundary-bug-20261125T012715Z/status.tmp /data/home/root/faultlab/runs/adapter-boundary-bug-20261125T012715Z/status.json
exit "$code"
