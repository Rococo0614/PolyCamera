"""Run under the Python interpreter on the host that owns SpeosRPC."""
import os,datetime,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
def main():
    print('PolyCamera | Speos | 每帧一个灯位')
    print('1  第 55 灯 Direct 偏振仿真（默认）    2  全部 100 灯 Direct')
    print('3  第 55 灯 Inverse 全图成像            4  100 灯 Inverse 裁切图，耗时较长')
    print('5  导出第 55 灯两种 .speos 文件         6  离线输入校验')
    print('7  第 55 灯 Direct 不申请 Stokes 分层   8  仅测试连接，不提交仿真')
    print('0  退出')
    fast = '--led55' in sys.argv[1:]
    option='1' if fast else (input('选择任务 [1] > ').strip() or '1')
    if option=='0': return
    if option not in list('12345678'): raise ValueError('菜单编号无效')
    extra=[]
    if option!='6':
        mode='A' if fast else (input('A 连接现有 SpeosRPC，L 启动独立服务 [A] > ').strip().upper() or 'A')
        if mode=='A':
            port='50098' if fast else (input('已运行的本机服务端口 [50098] > ').strip() or '50098')
            extra=['--attach','--port',str(int(port))]
        elif mode=='L': extra=['--launch']
        else: raise ValueError('模式无效')
    op=ROOT/'results'/datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    op.mkdir(parents=True)
    print('本次日志',op/'run.log',flush=True)
    def run(*args):
        cmd=[sys.executable,'-u',*map(str,args),*extra]
        with (op/'run.log').open('a',encoding='utf-8') as log:
            log.write(' '.join(cmd[1:])+'\n')
            with subprocess.Popen(cmd,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                    text=True,encoding='utf-8',errors='replace',env={**os.environ,'PYTHONIOENCODING':'utf-8'}) as proc:
                for line in proc.stdout:
                    print(line,end='',flush=True)
                    log.write(line)
                    log.flush()
            if proc.returncode: raise SystemExit(proc.returncode)
    target='speos/targeted.py'
    img='inverse/image_scan.py'
    if option=='8':
        run('speos/pc_session.py')
        return
    if option=='6':
        run(target,'verify')
        run(img,'--check')
        print('输入校验完成，未求解。')
        return
    if option in ('1','2','5','7'):
        params=['--all'] if option=='2' else ['--ids','55']
        if option=='7': params+=['--no-layers']
        run(target,'export' if option=='5' else 'run','--out',op,*params)
        print('Direct 目录',op)
    if option in ('3','4','5'):
        params=['--first','1','--last','100','--passes','128','--crop'] if option=='4' else ['--first','55','--passes','16']
        if option=='5': params+=['--export']
        run(img,*params)
    print('请检查输出文件、光斑和收敛性。')
if __name__=='__main__': main()
