"""Configure/verify server-only WeChat credentials without opening a listener."""
import argparse
import getpass
import json
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description='本机微信登录配置（密钥加密保存，不写入小程序）')
    parser.add_argument('--status', action='store_true')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--env-version', choices=('develop', 'trial', 'release'), default='develop')
    args = parser.parse_args()
    from src.utils.miniprogram_wechat_config import load_settings, save_settings
    from src.utils.miniprogram_wechat import WeChatClient
    from fastapi import HTTPException
    try:
        if not args.status and not args.check:
            project = json.loads((ROOT/'miniprogram/project.config.json').read_text(encoding='utf-8'))
            appid = project['appid']
            print('正在配置小程序：'+appid)
            print('密钥输入不会显示；留空将取消，不覆盖已有配置。')
            secret = getpass.getpass('请粘贴 AppSecret 后按回车：').strip()
            if not secret:
                print('已取消。')
                return 0
            save_settings(appid, secret, args.env_version)
            del secret
            print('已使用当前 Windows 账号加密保存，后端启动时会自动读取。')
        settings = load_settings()
        print('AppID：'+settings['appid'])
        print('扫码版本：'+settings['env_version'])
        print('服务端凭据：已配置（密钥不显示）')
        if args.check:
            image = WeChatClient().qr_image(secrets.token_urlsafe(18))
            print('微信凭据校验、小程序码生成：成功（'+str(len(image))+' bytes）')
            print('本次未创建登录会话，也未启动后端服务。')
        return 0
    except ValueError as exc:
        print('配置检查失败：'+str(exc))
        return 1
    except HTTPException as exc:
        print('微信接口检查失败：'+str(exc.detail))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
