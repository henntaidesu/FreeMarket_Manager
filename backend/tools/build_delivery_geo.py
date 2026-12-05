# -*- coding: utf-8 -*-
"""生成「购入热点地图」的边界数据与市区町村名称表（一次性离线脚本，不在运行时调用）。

输入目录 <dl>：
  japan.geojson   ← https://raw.githubusercontent.com/dataofjapan/land/master/japan.geojson
  muni/01..47.json ← https://raw.githubusercontent.com/smartnews-smri/japan-topography/main/data/municipality/geojson/s0010/N03-21_<NN>_210101.json

用法：python -m tools.build_delivery_geo <dl> src/delivery_tracking/geo_seed src/delivery_tracking
输出：<seed>/japan.json、<seed>/muni/<NN>.json、<seed>/muni_all.json（启动时导入库表 geo_boundaries）、<backend>/_municipality_data.py
"""
import json, os, sys

TOL = 0.012
def dp(pts, tol):
    if len(pts) < 3: return pts
    keep=[False]*len(pts); keep[0]=keep[-1]=True
    stack=[(0,len(pts)-1)]
    while stack:
        a,b=stack.pop(); ax,ay=pts[a]; bx,by=pts[b]
        dx,dy=bx-ax,by-ay; L=(dx*dx+dy*dy)**.5 or 1e-12
        best,bi=0,-1
        for i in range(a+1,b):
            px,py=pts[i]
            d=abs(dy*px-dx*py+bx*ay-by*ax)/L if (dx or dy) else ((px-ax)**2+(py-ay)**2)**.5
            if d>best: best,bi=d,i
        if best>tol: keep[bi]=True; stack+= [(a,bi),(bi,b)]
    return [p for p,k in zip(pts,keep) if k]
def area(r):
    return abs(sum(r[i][0]*r[i+1][1]-r[i+1][0]*r[i][1] for i in range(len(r)-1)))/2

dl, web, backend = sys.argv[1], sys.argv[2], sys.argv[3]  # web = 边界种子目录
PREFS = ["北海道","青森県","岩手県","宮城県","秋田県","山形県","福島県","茨城県","栃木県","群馬県","埼玉県","千葉県","東京都","神奈川県","新潟県","富山県","石川県","福井県","山梨県","長野県","岐阜県","静岡県","愛知県","三重県","滋賀県","京都府","大阪府","兵庫県","奈良県","和歌山県","鳥取県","島根県","岡山県","広島県","山口県","徳島県","香川県","愛媛県","高知県","福岡県","佐賀県","長崎県","熊本県","大分県","宮崎県","鹿児島県","沖縄県"]
os.makedirs(os.path.join(web, 'muni'), exist_ok=True)

def rings_of(geom):
    polys = geom['coordinates'] if geom['type'] == 'MultiPolygon' else [geom['coordinates']]
    return polys

def simp(polys, tol, min_area, nd):
    out = []
    for poly in polys:
        outer = poly[0]
        if area(outer) < min_area: continue
        r = dp(outer, tol)
        if len(r) < 4: continue
        out.append([[[round(x, nd), round(y, nd)] for x, y in r]])
    if not out:
        big = max(polys, key=lambda p: area(p[0]))
        out = [[[[round(x, nd), round(y, nd)] for x, y in big[0]]]]
    return out

# 1) 县级
g = json.load(open(os.path.join(dl, 'japan.geojson'), encoding='utf-8'))
feats = []
for f in g['features']:
    name = f['properties']['nam_ja']
    res = []
    for poly in rings_of(f['geometry']):
        outer = poly[0]
        lon = sum(p[0] for p in outer) / len(outer); lat = sum(p[1] for p in outer) / len(outer)
        if name == '沖縄県':
            if lon < 126.5 or lat < 25.9 or lon > 128.6: continue
        elif lat < 30 and name != '鹿児島県': continue
        if area(outer) < 0.004: continue
        r = dp(outer, 0.012)
        if len(r) < 4: continue
        if name == '沖縄県':
            r = [[p[0] + 3.5, p[1] + 10.2] for p in r]
        res.append([[[round(x, 3), round(y, 3)] for x, y in r]])
    feats.append({"type": "Feature", "properties": {"name": name, "code": f"{PREFS.index(name)+1:02d}"},
                  "geometry": {"type": "MultiPolygon", "coordinates": res}})
json.dump({"type": "FeatureCollection", "features": feats}, open(os.path.join(web, 'japan.json'), 'w', encoding='utf-8'),
          ensure_ascii=False, separators=(',', ':'))

# 2) 市区町村
table = []
all_feats = []  # muni-all：全国市区町村合并（全国图放大时用），远岛 / 沖縄插图规则与县级全国图一致
total = 0
for i, pref in enumerate(PREFS, 1):
    src = json.load(open(os.path.join(dl, 'muni', f'{i:02d}.json'), encoding='utf-8'))
    groups = {}
    for f in src['features']:
        p = f['properties']
        code = p.get('N03_007')
        if not code: continue
        groups.setdefault(code, {"p": p, "polys": []})["polys"] += rings_of(f['geometry'])
    feats = []
    for code, gdata in sorted(groups.items()):
        p = gdata['p']
        n3, n4 = p.get('N03_003') or '', p.get('N03_004') or ''
        ward = n3.endswith('市') and n4.endswith('区')
        name = n3 + n4 if ward else (n4 or n3)
        full = n3 + n4
        table.append([code, pref, name, full])
        polys = gdata['polys']
        country = []
        for pl in polys:
            outer = pl[0]
            lon = sum(q[0] for q in outer) / len(outer); lat = sum(q[1] for q in outer) / len(outer)
            if pref == '沖縄県':
                if lon < 126.5 or lat < 25.9 or lon > 128.6: continue
                pl = [[[q[0] + 3.5, q[1] + 10.2] for q in ring] for ring in pl]
            elif lat < 30 and pref != '鹿児島県': continue
            country.append(pl)
        if country:
            all_feats.append({"type": "Feature", "properties": {"name": code, "label": name, "pref": pref},
                              "geometry": {"type": "MultiPolygon",
                                           "coordinates": simp(country, 0.002, 0.00003, 4)}})
        if pref == '東京都':  # 小笠原・伊豆诸岛的远岛会把视图拉得很大
            polys = [pl for pl in polys if pl[0][0][1] > 34.4] or polys
        feats.append({"type": "Feature", "properties": {"name": name, "code": code},
                      "geometry": {"type": "MultiPolygon", "coordinates": simp(polys, 0.0015, 0.00002, 4)}})
    path = os.path.join(web, 'muni', f'{i:02d}.json')
    json.dump({"type": "FeatureCollection", "features": feats}, open(path, 'w', encoding='utf-8'),
              ensure_ascii=False, separators=(',', ':'))
    total += os.path.getsize(path)
path = os.path.join(web, 'muni_all.json')
json.dump({"type": "FeatureCollection", "features": all_feats}, open(path, 'w', encoding='utf-8'),
          ensure_ascii=False, separators=(',', ':'))
print('muni_all KB', os.path.getsize(path) // 1024, 'features', len(all_feats))
s = json.dumps(table, ensure_ascii=False, separators=(',', ':'))
HEAD = (
    '# -*- coding: utf-8 -*-',
    '"""市区町村一覧（自动生成，勿手改）：``[行政代码, 都道府县, 显示名, N03_003+N03_004]``。',
    '',
    '来源：国土数値情報 行政区域（N03，2021-01-01），经 smartnews-smri/japan-topography 精简；',
    '与 ``webside/public/static/geo/muni/*.json`` 由同一脚本生成，代码一一对应。',
    '写成 .py 而不是 .json：PyInstaller 打包只收 Python 模块，不额外配置 datas 就带不上数据文件。',
    '"""',
)
q = "'" * 3
open(os.path.join(backend, '_municipality_data.py'), 'w', encoding='utf-8').write(
    chr(10).join(HEAD) + chr(10) + 'DATA = ' + q + s + q + chr(10))
print('muni total KB', total // 1024, 'entries', len(table))
