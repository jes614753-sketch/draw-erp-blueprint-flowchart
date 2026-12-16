"""核查当前渲染器输出的原尺寸 PNG，含自动路径、折线和渲染差异。"""
import sys
import json
from pathlib import Path

import swimlane as _sl
from PIL import Image, ImageDraw, ImageFont

INSET = 5  # 像素扫描时从节点边框内缩的像素数（超采样边框 ~6px，取 5 保守避开）


# ─── 节点几何计算（与渲染器 swimlane.py 完全一致）───
def boxes(layout):
    result = {}
    for key,node in layout["nodes"].items():
        l,t,r,b = node["box"]
        result[key] = dict(node,x1=int(l),y1=int(t),x2=int(r),y2=int(b))
    return result,layout["lanes"],layout["lane_w"]


def compute_node_boxes(spec):
    layout = {}
    _sl.render_swimlane(spec,layout=layout)
    return boxes(layout)


def scan_node_penetration(img, nodes, min_run=30):
    """扫描每个节点的内部（内缩 INSET 避开描边），找出连续 ≥ min_run 像素的水平线段。

    线色判据（v1.2.2）：渲染器 4× 超采样 + LANCZOS 降采样后，线色 (60,60,60)
    会变淡到 ~99-160，旧判据 gray_hi=90 会漏检（2026-08-26 实测 y=680 处
    穿 retro 的线为 99,99,99 未被检出）。新判据：三通道近似相等（灰），
    35 ≤ 通道值 < 210（排除节点文字 dark=(25,25,25) 与白底）。
    边框像素受 INSET=5 保护不会被扫进；文字笔画连续 run 远小于 30px 不会误报。
    """
    img = img.convert("RGB")
    issues = []
    for nid, nb in nodes.items():
        x1, y1, x2, y2 = nb["x1"], nb["y1"], nb["x2"], nb["y2"]
        if x2 - x1 < 2 * INSET or y2 - y1 < 2 * INSET:
            continue
        # doc 形状有波浪底（wave=9，波峰向上进入节点内部 9px）：
        # 底部 9px+INSET 区域的波形曲线会被误判为穿框线，扫描时排除。
        # paper 形状裁角在底边角落，不影响水平 run，无需处理。
        y_bot = y2 - INSET
        if nb.get("type") == "doc":
            y_bot = y2 - INSET - 11
        for y in range(y1 + INSET, y_bot):
            run = 0
            max_run = 0
            for x in range(x1 + INSET, x2 - INSET):
                r, g, b = img.getpixel((x, y))
                if (35 <= r < 210 and 35 <= g < 210 and 35 <= b < 210
                        and max(r, g, b) - min(r, g, b) <= 12):
                    run += 1
                    max_run = max(max_run, run)
                else:
                    run = 0
            if max_run >= min_run:
                issues.append(f"穿框：节点 {nid} y={y} 内部有 {max_run}px 连续灰线")
    return issues


# ─── 扫描 2：path 起末点是否在节点边框上 ───
def scan_routes(spec, layout):
    issues = []
    for ar,points in zip(spec.get("arrows",[]),layout["routes"]):
        name = f"{ar['from']} -> {ar['to']}"
        for i,((x,y),(u,v)) in enumerate(zip(points,points[1:])):
            if x!=u and y!=v:
                issues.append(f"{name} 第 {i+1} 段斜线")
                continue
            if i==len(points)-2 and abs(x-u)+abs(y-v)<spec.get("config",{}).get("arrow_sz",8):
                issues.append(f"{name} 末段短于箭头")
            for key,node in layout["nodes"].items():
                l,t,r,b = node["box"]
                if x==u and l<x<r:
                    lo = _sl.boundary(node,(x,t),(x,t-1))[1]
                    hi = _sl.boundary(node,(x,b),(x,b+1))[1]
                    overlap = min(hi,max(y,v))-max(lo,min(y,v))
                elif y==v and t<y<b:
                    lo = _sl.boundary(node,(l,y),(l-1,y))[0]
                    hi = _sl.boundary(node,(r,y),(r+1,y))[0]
                    overlap = min(hi,max(x,u))-max(lo,min(x,u))
                else:
                    continue
                if overlap>0.01:
                    issues.append(f"{name} 第 {i+1} 段穿过 {key}")
    return issues


def main(spec_path,img_path):
    from PIL import ImageChops
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8-sig"))
    layout = {}
    try:
        expected = _sl.render_swimlane(spec,layout=layout)
    except ValueError as exc:
        print("布局未通过",exc)
        return 1
    for name in layout["changes"]:
        print("已改道",name)
    for msg in layout["warnings"]:
        print("需目检",msg)
    img = Image.open(img_path).convert("RGB")
    if img.size!=expected.size:
        print("尺寸与规格不一致",img.size,expected.size)
        return 1
    nodes,_,_ = boxes(layout)
    # 去掉绘制连线前已有的文字和边框，避免把汉字横笔误判为穿框。
    changed = ImageChops.difference(img,layout["background"]).convert("L")
    lines = Image.composite(img,Image.new("RGB",img.size,"white"),changed.point(lambda v: 255 if v>10 else 0))
    all_issues = scan_node_penetration(lines,nodes)+scan_routes(spec,layout)
    for txt,l,t,r,b in layout["text"]:
        if l<0 or t<0 or r>img.width or b>img.height:
            all_issues.append(f"文字超出画布 {txt}")
        for key,node in nodes.items():
            x,y,u,v=node["box"]
            if x<=(l+r)/2<=u and y<=(t+b)/2<=v:
                if l<x+2 or r>u-2 or t<y+2 or b>v-(11 if node["type"]=="doc" else 2):
                    all_issues.append(f"文字贴边 {key} {txt}")
                elif node["type"]=="decision" and (r-l)/(u-x)+max(abs(t-node["cy"]),abs(b-node["cy"]))*2/(v-y)>.98:
                    all_issues.append(f"文字贴菱形边 {key} {txt}")
    if ImageChops.difference(img,expected).getbbox():
        all_issues.append("成图与当前脚本重绘结果不同，请核对字体、版本及源文件")
    print()
    if all_issues:
        print("=" * 60)
        print(f"共发现 {len(all_issues)} 处问题：")
        for i, iss in enumerate(all_issues, 1):
            print(f"  {i}. {iss}")
        print("=" * 60)
        return 1
    if layout["warnings"]:
        print("REVIEW_REQUIRED 需目检交叉线")
        return 2
    print("GEOMETRY_OK 几何扫描通过")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("用法: python _geometry_self_check.py <spec.json> <rendered.png>")
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2]))
