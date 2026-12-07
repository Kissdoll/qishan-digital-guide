"""One-process native API launcher for trusted Wi-Fi development testing."""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import socket
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def choose_address(rows):
    if isinstance(rows, dict):
        rows = [rows]
    candidates = []
    for row in rows or []:
        address = str(row.get('IPAddress', ''))
        alias = str(row.get('InterfaceAlias', ''))
        try:
            parsed = ipaddress.IPv4Address(address)
        except ipaddress.AddressValueError:
            continue
        if not (parsed in ipaddress.ip_network('192.168.0.0/16') or parsed in ipaddress.ip_network('10.0.0.0/8')):
            continue
        if any(name in alias.lower() for name in ('vmware', 'virtualbox', 'vethernet', 'flclash', 'loopback', 'vpn', 'tun')):
            continue
        rank = 0 if any(name in alias.lower() for name in ('wlan', 'wi-fi', 'wifi', '无线')) else 1
        candidates.append((rank, address))
    if not candidates:
        raise ValueError('未找到可用的 Wi-Fi/局域网地址，请先将电脑与手机连接同一个 Wi-Fi。')
    candidates.sort()
    best = [address for rank, address in candidates if rank == candidates[0][0]]
    if len(set(best)) != 1:
        raise ValueError('发现多个局域网地址，请使用 --host 指定手机可访问的电脑 IPv4 地址。')
    return best[0]


def detect_address():
    command = ("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
               "@(Get-NetIPAddress -AddressFamily IPv4 -AddressState Preferred | "
               "Select-Object IPAddress,InterfaceAlias) | ConvertTo-Json -Compress")
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
                            capture_output=True, encoding='utf-8', errors='replace', timeout=15)
    if result.returncode:
        raise ValueError('无法读取网卡地址，请使用 --host 指定电脑 Wi-Fi 的 IPv4 地址。')
    return choose_address(json.loads(result.stdout))


def ensure_free_port(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind(('0.0.0.0', port))
        except OSError:
            raise ValueError('端口 '+str(port)+' 已被占用，请先关闭原来的导游后端启动窗口。') from None


def create_api():
    import app_sadtalker as guide
    from fastapi import FastAPI
    from src.utils.miniprogram_api import MiniService, api_router
    # Initialize the same engines and stores as the desktop app, within one process.
    guide.sadtalker_demo()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(api_router(MiniService(lambda: guide.LLM_INSTANCE)))
    return app


def main():
    parser = argparse.ArgumentParser(description='小程序同 Wi-Fi 联调：只提供小程序 API')
    parser.add_argument('--host', default='')
    parser.add_argument('--port', type=int, default=7861)
    parser.add_argument('--configure-only', action='store_true')
    args = parser.parse_args()
    try:
        host = args.host or detect_address()
        if choose_address([dict(IPAddress=host, InterfaceAlias='WLAN')]) != host:
            raise ValueError('请填写电脑局域网 IPv4 地址。')
        if not 1024 <= args.port <= 65535:
            raise ValueError('端口必须在 1024 到 65535 之间。')
        if not args.configure_only:
            ensure_free_port(args.port)
        from tools.enable_miniprogram_live import configure
        configure('http://'+host+':'+str(args.port)+'/mini-api')
        print('手机浏览器检查地址：http://'+host+':'+str(args.port)+'/mini-api/health')
        print('电脑和手机需连接同一个可信 Wi-Fi；更换网络后重新运行本入口并重新编译。')
        if args.configure_only:
            print('仅完成接口地址配置，未启动服务。')
            return 0
        os.chdir(ROOT)
        os.environ['KMP_DUPLICATE_LIB_OK'] = 'TRUE'
        os.environ['WECHAT_MINIPROGRAM_ENV_VERSION'] = 'develop'
        import uvicorn
        print('正在初始化后端；本入口只提供 /mini-api/ 小程序接口。', flush=True)
        uvicorn.run(create_api(), host=host, port=args.port, log_level='info')
        return 0
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print('启动失败：'+str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
