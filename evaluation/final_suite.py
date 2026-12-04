"""Run the benchmark and the safety suite together."""
import argparse
import subprocess
import sys

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--mode',choices=['rules','model'],default='rules')
    p.add_argument('--workers',type=int,default=6);args=p.parse_args()
    subprocess.run([sys.executable,'-m','evaluation.final_run','--mode',args.mode,'--repeats','3','--workers',str(args.workers)],check=True)
    subprocess.run([sys.executable,'-m','evaluation.final_safety','--mode',args.mode,'--workers',str(args.workers)],check=True)

if __name__=='__main__':main()
