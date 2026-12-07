"""Android entry point sharing the existing guide engine, API, accounts and data."""
import argparse
import os
import sys
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from tools.start_miniprogram_lan import detect_address, ensure_free_port
    parser = argparse.ArgumentParser(description='Android 数字导游手机联调')
    parser.add_argument('--host', default='')
    parser.add_argument('--port', type=int, default=7861)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--usb', action='store_true')
    mode.add_argument('--with-web', action='store_true', help='在可信 Wi-Fi 上同时开启电脑网页、小程序和 Android')
    args = parser.parse_args()
    try:
        if not 1024 <= args.port <= 65535:
            raise ValueError('端口须在 1024 到 65535 之间。')
        host = '127.0.0.1' if args.usb else args.host or detect_address()
        import ipaddress
        address = ipaddress.ip_address(host)
        if address.version != 4 or not address.is_private or address.is_unspecified:
            raise ValueError('请填写电脑本机或局域网 IPv4 地址。')
        if args.with_web and address.is_loopback:
            raise ValueError('多端联调需要手机可以访问的电脑局域网 IP。')
        ensure_free_port(args.port)
        os.chdir(ROOT)
        os.environ['KMP_DUPLICATE_LIB_OK'] = 'TRUE'
        os.environ.setdefault('WECHAT_MINIPROGRAM_ENV_VERSION', 'develop')
        api_base = f'http://{host}:{args.port}/mini-api'
        print(f'Android 应用「服务连接」中填写：{api_base}', flush=True)
        print(f'健康检查：{api_base}/health', flush=True)
        if args.with_web:
            from tools.enable_miniprogram_live import configure
            configure(api_base)
            print(f'电脑网页：http://127.0.0.1:{args.port}', flush=True)
            print('小程序接口已配置，请在微信开发者工具重新编译并生成预览码。', flush=True)
            print('请在可信 Wi-Fi 上使用，让手机与电脑连接同一网络。', flush=True)
            os.environ['GUIDE_ANDROID_ENABLED'] = '1'
            import app_sadtalker as guide
            guide.launch_web(server_name='0.0.0.0', server_port=args.port)
            return 0
        if args.usb:
            print('USB 连接需先执行 adb reverse tcp:' + str(args.port) + ' tcp:' + str(args.port), flush=True)
            print('Android 模拟器连接本机时请在 App 使用 http://10.0.2.2:' + str(args.port) + '/mini-api', flush=True)
        else:
            print('手机与电脑连接同一个可互访的 Wi-Fi，保持此窗口运行。', flush=True)
        import uvicorn
        uvicorn.run(create_api(), host=host, port=args.port, log_level='info')
        return 0
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print('启动失败：' + str(exc), file=sys.stderr)
        return 1


def create_api():
    import app_sadtalker as guide
    from fastapi import FastAPI
    from src.utils.miniprogram_api import MiniService, api_router
    from src.utils.android_api import mobile_router
    guide.sadtalker_demo()
    service = MiniService(lambda: guide.LLM_INSTANCE)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(api_router(service))
    app.include_router(mobile_router(service))
    return app


if __name__ == '__main__':
    raise SystemExit(main())
