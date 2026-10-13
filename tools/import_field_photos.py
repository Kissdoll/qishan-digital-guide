# -*- coding: utf-8 -*-
"""把实地采景的照片处理进 assets/spots/，并把导览图接成 assets/scenic_map.jpg。

    D:\\kissdoll\\Anaconda3\\python.exe tools/import_field_photos.py

只读源文件夹，不改动它；可以反复执行，输出是幂等的。

**尺寸不是拍脑袋定的，是照着界面量出来的**：
  · 列表缩略图  30×30 正方形、object-fit:cover  → 按中心裁切，主体偏了就被裁掉
  · 弹窗大图    宽 216px
  · 图册卡片    168×118（约 1.4:1）、object-fit:cover → 4:3 几乎不裁，竖图会裁掉大半
  · 照片要进 git，体积会永久留在历史里         → 单张 ≤500KB
所以统一按 **4:3 横构图 + JPEG q85** 落地，长边尽量保持 ≥1600。

⚠️ 输出文件名必须与 assets/scenic_map.html 里 ATTRACTIONS 的 img 字段逐字一致，
   也和 src/utils/scenic_spots.py 的解析约定一致（相对 assets/、全小写）。
"""
import os
import sys

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(ROOT, '旗山万佛寺实地采景图片及其经纬度')
PHOTO_DIR = os.path.join(SRC_DIR, '旗山万佛寺照片')
GUIDE_SRC = os.path.join(PHOTO_DIR, '导览图.jpg')
OUT_DIR = os.path.join(ROOT, 'assets', 'spots')
GUIDE_OUT = os.path.join(ROOT, 'assets', 'scenic_map.jpg')

Q = 85
MAX_KB = 500

# 竖图按「主体在画面中的高度位置」偏移裁切：0.5 = 正中。
# 上客堂那张是正对山门的对称构图、匾额在上半部，实测居中裁切刚好收全殿身。
CANDS = os.path.join(PHOTO_DIR, '观音岛放生池')
# (源文件, 目标文件名, 竖图裁切重心)
SPEC = [
    ('山门.jpg',                     'shanmen.jpg',                  None),
    (os.path.join(CANDS, 'e3e17c07d45c70e432d86f5d7e5ac9d5.jpg'),
                                     'fangshengchi_guanyindao.jpg',  0.5),
    ('天王殿.jpg',                   'tianwang_dian.jpg',            None),
    ('大雄宝殿.jpg',                 'daxiong_baodian.jpg',          None),
    ('五观堂.jpg',                   'wuguantang_wanyuanzhai.jpg',   None),
    ('石松寺.jpg',                   'shisong_gusi.jpg',             None),
    ('入不二门牌坊.jpg',             'rubuermen_paifang.jpg',        None),
    ('罗汉园.jpg',                   'luohan_yuan.jpg',              None),
    ('弘法楼.jpg',                   'hongfa_lou.jpg',               None),
    ('上客堂.jpg',                   'shangke_tang.jpg',             0.5),
    ('尊客堂.jpg',                   'zunke_tang.jpg',               None),
    ('迎宾楼.jpg',                   'yingbin_lou.jpg',              None),
    ('万福讲堂.jpg',                 'wanfu_jiangtang.jpg',          None),
    ('中医慈善堂.jpg',               'zhongyi_cishan_tang.jpg',      None),
    ('万佛素素食餐厅.jpg',           'sushicanting.jpg',             None),
]


def crop43(im, weight):
    """裁成 4:3 横构图。weight 是竖图的裁切重心（0=偏上, 1=偏下）。"""
    w, h = im.size
    if w / h > 4 / 3 + 0.01:                      # 太宽（如 16:9）→ 左右各裁一点
        nw = int(round(h * 4 / 3))
        x = (w - nw) // 2
        return im.crop((x, 0, x + nw, h))
    if h / w > 3 / 4 + 0.01:                      # 太高（竖图）→ 上下裁，按重心取
        nh = int(round(w * 3 / 4))
        y = int(round((h - nh) * (weight if weight is not None else 0.5)))
        return im.crop((0, y, w, y + nh))
    return im                                     # 本来就是 4:3


def save_jpeg(im, path):
    """存 JPEG，超 500KB 就降质量重存（照片要进 git，体积不降不行）。"""
    for q in (Q, 80, 75, 70, 65, 60):
        im.save(path, 'JPEG', quality=q, optimize=True, progressive=True)
        kb = os.path.getsize(path) / 1024
        if kb <= MAX_KB:
            return q, kb
    return q, kb


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    print(f'源目录: {SRC_DIR}')
    print('-' * 78)
    print(f'{"目标文件":32s} {"原始尺寸":>12s} {"输出尺寸":>12s} {"体积":>8s}  q')
    print('-' * 78)

    rows, bad = [], []
    for srcname, dest, weight in SPEC:
        sp = os.path.join(PHOTO_DIR, srcname)
        if not os.path.isfile(sp):
            bad.append(f'源文件不存在: {srcname}')
            continue
        im = Image.open(sp)
        im = im.convert('RGB')
        ow, oh = im.size
        im = crop43(im, weight)
        dp = os.path.join(OUT_DIR, dest)
        q, kb = save_jpeg(im, dp)
        rows.append((dest, (ow, oh), im.size, kb))
        print(f'{dest:32s} {ow:5d}x{oh:<6d} {im.size[0]:5d}x{im.size[1]:<6d} '
              f'{kb:7.0f}K  {q}')
        if kb > MAX_KB:
            bad.append(f'{dest} 压到 q{q} 仍 {kb:.0f}KB')

    # 导览图。它换成了 .jpg（PNG 会大出三四倍），所以 GUIDE_IMAGE / 自检 /
    # .gitignore 三处都要跟着改 —— 只放文件不改那三处的话，git 会静默忽略它。
    if os.path.isfile(GUIDE_SRC):
        g = Image.open(GUIDE_SRC).convert('RGB')
        gq, gkb = save_jpeg(g, GUIDE_OUT)
        print(f'{"scenic_map.jpg (导览图)":32s} {g.size[0]:5d}x{g.size[1]:<6d} '
              f'{g.size[0]:5d}x{g.size[1]:<6d} {gkb:7.0f}K  {gq}')
        print(f'\n⭐ 导览图的像素尺寸是 [{g.size[0]}, {g.size[1]}]，'
              f'必须与 scenic_map.html 的 CONFIG.GUIDE_SIZE 完全一致')
    else:
        bad.append(f'导览图不存在: {GUIDE_SRC}')

    print('-' * 78)
    print(f'共 {len(rows)} 张景点照片 + 1 张导览图 → {OUT_DIR}')
    small = [r for r in rows if max(r[2]) < 1600]
    if small:
        print('提示：以下照片长边不足 1600（原始素材就是竖图，拉大只会变糊，故不放大）：')
        for d, o, n, kb in small:
            print(f'   {d}  原始 {o[0]}x{o[1]} → {n[0]}x{n[1]}')
    if bad:
        print('\n⚠️ 有问题的项：')
        for b in bad:
            print('   ', b)
        sys.exit(1)


if __name__ == '__main__':
    main()
