# -*- coding: utf-8 -*-
"""把画质优化要用的两个权重下下来（走 hf-mirror，带断点续传）。

    D:\\kissdoll\\Anaconda3\\envs\\sadtalker\\python.exe tools/fetch_weights.py
    ... tools/fetch_weights.py --only 512      # 只下其中一个
    ... tools/fetch_weights.py --check         # 只查在不在，不下载

两个文件都落在 .gitignore 覆盖的目录里，不进 git。

**下载走 curl，不走 urllib。** 不是图省事：本环境的 OpenSSL 3.6.3 解析 DER 那条
分支是坏的（`load_verify_locations(cadata=<DER>)` 一律报 [ASN1: NOT_ENOUGH_DATA]），
而 urllib 在 ssl.py 加载时就把 `_create_default_https_context` 绑死成
create_default_context 了，app_sadtalker 的启动补丁只能修到 SSLContext 那一层、
够不到这个绑定 —— 实测 urllib 下到一半就断、重试八次全断。curl 自带一套 SSL，
同一个 URL 实测 585 KB/s 稳定跑通。

所以脚本只做编排：调 curl 下载（`-C -` 续传、`--retry` 重试），自己负责大小校验
和「下完了就别再下」。

不要用 huggingface.co 的直链：国内大概率连不上，镜像的 resolve 路径是等价的
（同一个 etag，我核对过 512 权重的 content-length 与官方一致）。
"""
import argparse
import os
import shutil
import subprocess
import sys
import time

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

MIRROR = 'https://hf-mirror.com/vinthony/SadTalker-V002rc/resolve/main/'

FILES = [
    ('512', 'SadTalker_V0.0.2_512.safetensors', MIRROR + 'SadTalker_V0.0.2_512.safetensors',
     os.path.join(ROOT, 'checkpoints'), 725066984,
     '512 画质路线的生成器权重。与现有的 256 是同一套架构、不同的权重。'),
    ('gfpgan', 'GFPGANv1.4.pth',
     'https://github.com/TencentARC/GFPGAN/releases/download/v1.3.0/GFPGANv1.4.pth',
     os.path.join(ROOT, 'gfpgan', 'weights'), 348632874,
     '人脸增强（GFPGAN）路线的权重，接在渲染之后做一道修复。'),
]


def _curl():
    """找 curl。找不到就明确报错，不要退回 urllib —— 那个在本机必断，见模块注释。"""
    exe = shutil.which('curl')
    if not exe:
        print('❌ 找不到 curl。Git for Windows 自带（C:\\Program Files\\Git\\mingw64\\bin\\curl.exe），'
              '把它加进 PATH，或直接改用浏览器下载：')
        for key, name, url, dest_dir, expect, why in FILES:
            print(f'   {name} -> {dest_dir}')
            print(f'   {url}')
        sys.exit(2)
    return exe


def _size(path):
    return os.path.getsize(path) if os.path.isfile(path) else 0


def fetch(name, url, dest_dir, expect, why, retries=6):
    dest = os.path.join(dest_dir, name)
    os.makedirs(dest_dir, exist_ok=True)

    have = _size(dest)
    if have == expect:
        print(f'[跳过] {name} 已就位（{have:,} 字节）')
        return True
    if have > expect:
        # 比预期还大只可能是下串了（或者远端换了文件），续传接不上，重来
        print(f'[重来] {name} 本地 {have:,} 字节 > 预期 {expect:,}，删掉重下')
        os.remove(dest)
        have = 0

    print(f'\n=== {name} ===')
    print(f'  {why}')
    print(f'  目标 {dest_dir}')
    print(f'  预期 {expect:,} 字节，本地已有 {have:,}')

    curl = _curl()
    for attempt in range(1, retries + 1):
        have = _size(dest)
        if have == expect:
            break
        print(f'  第 {attempt}/{retries} 次…')
        t0 = time.time()
        # -C -        从已有字节数续传（单线程、不带进度条，所以我按大小自己报进度）
        # --retry     连接层面的抖动交给 curl 自己重试，不必回到外层
        # --fail      HTTP 4xx/5xx 要当失败，否则会把错误页当成权重写进文件
        cmd = [curl, '-L', '-C', '-', '--fail', '--show-error',
               '--retry', '5', '--retry-delay', '5', '--retry-all-errors',
               '--connect-timeout', '30', '-o', dest, url]
        rc = subprocess.call(cmd)
        got = _size(dest)
        if got == expect:
            print(f'  ✅ 完成 {got:,} 字节，用时 {(time.time()-t0)/60:.1f} 分')
            return True
        print(f'  curl 退出码 {rc}，现在 {got:,}/{expect:,} 字节，续传')
        time.sleep(3)

    got = _size(dest)
    print(f'\n  ❌ {name} 没下完：{got:,}/{expect:,} 字节。重跑本脚本会接着续。')
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', choices=['512', 'gfpgan'], help='只下一个')
    ap.add_argument('--check', action='store_true', help='只报状态，不下载')
    args = ap.parse_args()

    if args.check:
        for key, name, url, dest_dir, expect, why in FILES:
            got = _size(os.path.join(dest_dir, name))
            mark = '✅' if got == expect else ('⚠️ 没下完' if got else '❌ 缺')
            print(f'{mark} {name}  {got:,}/{expect:,}')
        return 0

    picked = [f for f in FILES if not args.only or f[0] == args.only]
    results = {}
    for key, name, url, dest_dir, expect, why in picked:
        results[key] = fetch(name, url, dest_dir, expect, why)

    print('\n' + '=' * 46)
    for key, name, url, dest_dir, expect, why in picked:
        print(f'{"✅" if results[key] else "❌"} {name}')
    if all(results.values()):
        print('\n权重已就位，可运行“启动器/电脑网页端/启动数字导游.bat”验证数字人视频生成。')
    return 0 if all(results.values()) else 1


if __name__ == '__main__':
    sys.exit(main())
