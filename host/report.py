"""Export a saved run as a standalone HTML report or JUnit XML."""
import argparse
import json
from pathlib import Path
from evaluate import evaluate_directory
from reporting import html_report, junit_report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('--format',choices=['html','junit'],default='html')
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    report=evaluate_directory(args.directory)
    if args.format=='junit':
        content=junit_report(args.directory.name,report)
    else:
        try: config=json.loads((args.directory/'config.json').read_text(encoding='utf-8-sig'))
        except (OSError,ValueError): config={}
        try: events=[json.loads(line) for line in (args.directory/'events.jsonl').read_text(encoding='utf-8-sig').splitlines() if line.strip()]
        except (OSError,ValueError): events=[]
        target=args.directory/'target.txt'
        content=html_report(args.directory.name,config,report,events,
                            target.read_text(encoding='utf-8-sig') if target.exists() else 'Target identity unavailable in this artifact directory.')
    output=args.output or args.directory/('report.html' if args.format=='html' else 'junit.xml')
    output.write_bytes(content)
    print(f"{report['verdict']}: {output}")
    return report['exit_code']


if __name__=='__main__': raise SystemExit(main())
