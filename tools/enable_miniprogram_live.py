"""User-invoked local setup; never copies server secrets into the mini-program."""
import argparse
import json
from pathlib import Path
import re
import shutil
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]


def configure(base):
    base=base.rstrip('/')
    parsed=urlsplit(base)
    if (parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path!='/mini-api'
            or not parsed.hostname):
        raise ValueError('请提供不含账号密码的景区API地址，以 /mini-api 结尾。')
    local=bool(re.fullmatch(r'localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+',parsed.hostname))
    if parsed.scheme!='https' and not (parsed.scheme=='http' and local):
        raise ValueError('正式服务必须使用HTTPS；本机联调可使用localhost或局域网HTTP。')
    target=ROOT/'miniprogram/config.js'
    text=target.read_text(encoding='utf-8-sig')
    for key,value in dict(mode='live',apiBase=base,allowLocalHttp=parsed.scheme=='http').items():
        pattern=r'(\b'+key+r'\s*:\s*)(?:"(?:[^"\\]|\\.)*"|\x27(?:[^\x27\\]|\\.)*\x27|true|false)'
        text,count=re.subn(pattern,lambda match:match[1]+json.dumps(value,ensure_ascii=False),text,count=1)
        if count!=1:raise ValueError('配置字段缺失：'+key)
    backup=ROOT/'output/miniprogram-config-before-live.js'
    backup.parent.mkdir(exist_ok=True)
    if not backup.exists():shutil.copyfile(target,backup)
    target.write_text(text,encoding='utf-8')
    print('小程序已配置真实接口：'+base)
    print('请重新编译小程序并登录现有网页游客账号。开发工具本机联调需允许本地域名；正式版必须配置合法HTTPS/WSS域名。')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--api-base',default='http://127.0.0.1:7861/mini-api')
    configure(parser.parse_args().api_base)
