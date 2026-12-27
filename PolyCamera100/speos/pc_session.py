"""Shared session handling for local PySpeos. An attached daemon is never stopped."""
from contextlib import contextmanager
from importlib.metadata import version
import os
import platform
import socket
import sys
import tempfile
from pathlib import Path
import warnings
import time

MAX_BYTES=256*1024**2
def native_job(server, sim, gpu=False):
    """Use the native 0.10.0 job API and poll short jobs more often than every 5 s."""
    from ansys.speos.core.kernel.job import ProtoJob
    sim._check_job()
    if sim.job_link is not None:
        if sim.job_link.get_state().state != ProtoJob.State.FINISHED:
            raise RuntimeError("Previous job is not complete")
        sim.job_link.delete()
        sim.job_link = None
    sim._job.job_type = ProtoJob.Type.GPU if gpu else ProtoJob.Type.CPU
    sim.commit()
    sim.job_link = server.client.jobs().create(message=sim._job)
    job = sim.job_link
    job.start()
    while True:
        state = job.get_state().state
        if state == ProtoJob.State.FINISHED:
            return job.get_results().results
        if state in (ProtoJob.State.STOPPED, ProtoJob.State.IN_ERROR):
            raise RuntimeError(str(job.get_error()))
        time.sleep(.25)


def arguments(p):
    g=p.add_mutually_exclusive_group()
    g.add_argument('--attach',action='store_true',help='connect to the running local service (default)')
    g.add_argument('--launch',action='store_true',help='start a separate local service on a fresh port')
    p.add_argument('--port',type=int,default=None,help='default 50098 for attach, auto-selected for launch')
    p.add_argument('--timeout',type=int,default=8,help='seconds to wait for local attachment')
def check_options(args):
    rpc=getattr(args,'rpc',None) or getattr(args,'rpc_path',None)
    if args.attach and (rpc or args.version):
        raise ValueError('Choose --attach with --port OR use --launch with a version or executable path.')
    if args.port is not None and not (0<args.port<65536):
        raise ValueError('Port must be in 1..65535')
    if args.timeout<=0: raise ValueError('Timeout must be positive')
    return rpc
def new_port(port):
    with socket.socket() as s:
        s.bind(('127.0.0.1',port or 0))
        port=s.getsockname()[1]
    if os.name!='nt' and (Path(tempfile.gettempdir())/f'speosrpc_sock_{port}').exists():
        raise RuntimeError('Existing local endpoint. Use --attach or choose another port.')
    return port
@contextmanager
def session(args):
    from ansys.speos.core import Speos, launcher
    from ansys.speos.core.kernel.client import default_local_channel
    rpc=check_options(args)
    launch=bool(args.launch or args.version or rpc)
    print(f'Python {sys.version.split()[0]} | {platform.system()} | PySpeos {version("ansys-speos-core")}',flush=True)
    if launch:
        port=new_port(args.port)
        print('LAUNCH: separate local SpeosRPC server, port',port,flush=True)
        server=launcher.launch_local_speos_rpc_server(version=args.version,port=port,
                 speos_rpc_path=rpc,client_message_size=MAX_BYTES)
    else:
        port=args.port or 50098
        print('ATTACH: local SpeosRPC', 'Windows WNUA' if os.name=='nt' else 'Linux UDS',port,flush=True)
        ch=default_local_channel(port=port,message_size=MAX_BYTES)
        try:
            server=Speos(channel=ch,timeout=args.timeout)
        except BaseException:
            ch.close()
            print('连接未建立。核对 SpeosRPC_Server 和端口。Windows 服务需从 Windows Python 连接。'
                  '若只开了桌面软件，可用 START.cmd 的 L 模式启动单独服务。',file=sys.stderr)
            raise
    try:
        print('Channel connected:',server.client.target(),flush=True)
        yield server
    finally:
        # The launch path owns its process. In attach mode close just this channel.
        if launch: server.close()
        else: ch.close()
@contextmanager
def new_project(args):
    from ansys.speos.core import Project
    with session(args) as server:
        project=Project(speos=server)
        try:
            yield server,project
        except BaseException:
            # Never remove scene data while a job may still be active.
            print('Run interrupted. Check Speos job status and logs.',file=sys.stderr)
            raise
        else:
            # Never enumerate or touch other scenes. All result files have already been copied.
            try:
                scene=project.scene_link
                project.delete()
                scene.delete()
            except Exception as e:
                warnings.warn('Unable to clean up this temporary scene: '+str(e))
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description='Check connection only, no scene or job')
    arguments(p)
    p.add_argument('--version')
    p.add_argument('--rpc')
    with session(p.parse_args()) as service:
        print('Connection check complete. No optical job was submitted.')
