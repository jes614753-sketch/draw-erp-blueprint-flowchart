# -*- coding: utf-8 -*-
"""
泳道图（Swimlane）生成器
========================
把「流程链路」式的文字描述，渲染为白底、非彩色、可放进文档的泳道流程图。

渲染采用 4× 超采样 + LANCZOS 降采样，实现全画布抗锯齿（线条、曲线、文字均平滑）。

符号集（蓝图风格：纯白底、细线、仅粉红一种填色）：
- start / end   → 圆角胶囊形（开始 / 结束）
- task          → 圆角矩形（系统处理）
- manual        → 圆角矩形（人工处理，粉红填充 #FCE4EC）
- doc           → 波浪底文档形（系统生成单据）
- paper         → 左上缺角矩形（手工单据 / 报表）
- process       → 圆角矩形 + 左右两侧竖线（预先定义的进程 / 子流程）
- decision      → 菱形（判定，含"是/否"输出）

连线：
- 默认细实线箭头（业务连接线，1.5px 设计单位）
- arrows[].dashed=true → 虚线箭头（引用连接线，用于备注性指示）
- 箭头尺寸 8px（设计单位），张开角度 0.4

两种用法：
1) 命令行：
   python swimlane.py example -o out.png          # 内置示例
   python swimlane.py spec.json -o out.png        # 读取 JSON 规格
   python swimlane.py demo -o out.png            # 符号对照图
2) 被 md_to_docx.py 在解析 ```swimlane 代码块时调用，自动嵌图。

规格字段见文件底部 EXAMPLE_SPEC、DEMO_SPEC 与 SKILL.md 说明。
"""

import json
import math
import os
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont


# ── 默认配置（可被 spec["config"] 覆盖）──
DEFAULTS = {
    "width": 1400,
    "margin": 20,
    "lane_header_h": 36,
    "node_w": 200,
    "rx": 80,          # 开始/结束胶囊 x 半宽
    "ry": 18,          # 开始/结束胶囊 y 半高
    "border_w": 1.5,   # 节点/箭头边框宽度（设计单位；超采样后约 6px）
    "lane_border_w": 1, # 泳道外框/分隔线宽度
    "scale": 4,        # 超采样倍数（1=关闭抗锯齿）
    "bg": (255, 255, 255),
    "lane_bg": (255, 255, 255),         # 泳道区域纯白（无填色）
    "lane_header_bg": (255, 255, 255),  # 泳道表头纯白（无填色）
    "line": (60, 60, 60),               # 节点/箭头描边
    "dark": (25, 25, 25),                # 标题/节点主文字
    "sub": (110, 110, 110),              # 副文字
    "lane_border": (170, 170, 170),      # 泳道分隔线
    "lane_divider": (170, 170, 170),     # 泳道表头底线（弱化）
    "manual_fill": (252, 228, 236),      # 人工处理粉红填色
    "title_size": 22,
    "lane_size": 17,
    "node_size": 16,
    "sub_size": 13,
    "label_size": 12,
    "header_y": 32,    # 标题下方、泳道标题栏顶部
    "arrow_sz": 8,     # 箭头尺寸（设计单位）
    "font_candidates": [
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ],
}


def _pick_font_path(candidates):
    for p in candidates:
        if os.path.exists(p):
            return p
    return None


def boundary(node, p, q, gap=0):
    """沿端部线段求实际外轮廓，q 在节点外侧。"""
    x,y = p
    l,t,r,b = node["box"]
    cx,cy = node["cx"],node["cy"]
    rx,ry = (r-l)/2,(b-t)/2
    kind = node["type"]
    vertical = x == q[0]
    if not vertical and y != q[1]:
        raise ValueError(f"首尾线段须水平或垂直 {p} -> {q}")
    delta = q[1]-y if vertical else q[0]-x
    sign = 1 if delta>0 else -1
    offset = abs(x-cx) if vertical else abs(y-cy)
    span,half = (rx,ry) if vertical else (ry,rx)
    if offset >= span:
        raise ValueError(f"{node['id']} 端点偏离节点 {p}")
    reach = half
    if kind == "decision":
        reach *= 1-offset/span
    elif kind == "doc" and vertical and sign>0:
        reach -= 9*(1-(offset/rx)**2)
    elif kind == "paper" and sign<0:
        reach -= max(0,22-(x-l if vertical else y-t))
    else:
        radius = {"start":ry,"end":ry,"process":6,"task":3,"manual":3}.get(kind,0)
        if radius and offset > span-radius:
            reach -= radius-math.sqrt(max(0,radius**2-(offset-span+radius)**2))
    edge = (cy if vertical else cx)+sign*(reach+gap)
    return (x,edge) if vertical else (edge,y)


def route(A,B,path=None):
    ax,ay,bx,by = A["cx"],A["cy"],B["cx"],B["cy"]
    if path:
        pts = []
        for p in path:
            if not pts or tuple(p)!=pts[-1]:
                pts.append(tuple(p))
    elif ax==bx or ay==by:
        pts = [(ax,ay),(bx,by)]
    elif abs(ay-by)<min(A["h"],B["h"])/2:
        y = (ay+by)/2
        pts = [(ax,y),(bx,y)]
    else:
        pts = [(ax,ay),(ax,by),(bx,by)]
    if len(pts)<2:
        raise ValueError(f"路径缺少方向 {A['id']} -> {B['id']}")
    start = boundary(A,pts[0],pts[1])
    end = boundary(B,pts[-1],pts[-2],3)
    result = [start,*pts[1:-1],end]
    for i in (0,len(pts)-2):
        if sum((b-a)*(d-c) for a,b,c,d in zip(pts[i],pts[i+1],result[i],result[i+1]))<=0:
            raise ValueError(f"连线方向错误或空间不足 {A['id']} -> {B['id']}")
    return result


def segments(points):
    for (x,y),(u,v) in zip(points,points[1:]):
        if x==u and y!=v:
            yield False,x,min(y,v),max(y,v)
        elif y==v and x!=u:
            yield True,y,min(x,u),max(x,u)
        else:
            raise ValueError("路径须由非零水平线或垂直线组成")


def plan_routes(arrows, boxes, lanes, top, bottom, arrow_size, early=()):
    """保留可用的原路径。冲突时比较正交候选，无法安全连接则停止。"""
    used, routes, warnings = [], [], []
    changes, conflicts = [], []
    def candidates(a,b,original):
        yield original
        ax,ay,bx,by = a["cx"],a["cy"],b["cx"],b["cy"]
        start,end = (ax,ay),(bx,by)
        if ax==bx or ay==by:
            yield [start,end]
        if ax!=bx and ay!=by:
            yield [start,(ax,by),end]
            yield [start,(bx,ay),end]
        if ax!=bx:
            for y in [(ay+by)/2,a["box"][3]+24,a["box"][3]+12,b["box"][1]-18,b["box"][1]-24,
                      min(a["box"][1],b["box"][1])-32,max(a["box"][3],b["box"][3])+32]:
                yield [start,(ax,y),(bx,y),end]
        if ay!=by:
            for x in [(ax+bx)/2,*sorted([d+offset for d in lanes for offset in (-20,20)],key=lambda u:abs(ax-u))]:
                yield [start,(x,ay),(x,by),end]

            # 外侧绕行可避免跨越整排下游分支。
            for x in (lanes[0]+20,lanes[-1]-20):
                for y in (bottom-40,top+18):
                    yield [start,(x,ay),(x,y),(bx,y),end]
                    yield [start,(ax,y),(bx,y),end]

    def score(pts):
        parts = list(segments(pts))
        if parts[-1][3]-parts[-1][2] < arrow_size:
            raise ValueError("箭头末段过短")
        crosses = 0
        for i,(h,f,l,r) in enumerate(parts):
            if not h and min(abs(f-x) for x in lanes)<10:
                raise ValueError("竖线紧贴泳道线")
            for k,node in boxes.items():
                x,y,u,v = node["box"]
                # 端点按形状吸附，其他线段须避开完整包围框。
                if (i==0 and k==ar["from"]) or (i==len(parts)-1 and k==ar["to"]):
                    continue
                a,b,c,d = (x,y,u,v) if h else (y,x,v,u)
                if b-10<f<d+10 and l<c+10 and r>a-10:
                    raise ValueError(f"穿过或贴近节点 {k}")
            for g,z,m,n in used:
                if h==g:
                    if min(r,n)>max(l,m) and abs(f-z)<(35 if h else 10):
                        raise ValueError("箭头重叠或平行间距不足")
                elif l<=z<=r and m<=f<=n:
                    if min(z-l,r-z,f-m,n-f)<10:
                        raise ValueError("交点靠近折角或箭头")
                    crosses += 1
        return crosses, len(parts), sum(r-l for _,_,l,r in parts)

    if len({json.dumps(a,sort_keys=True) for a in arrows}) != len(arrows):
        raise ValueError("存在完全重复的箭头")
    # 先安排直连，再安排跨泳道分支，避免绕行线占用唯一的直连出口。
    def priority(item):
        idx,ar = item
        a,b = boxes.get(ar["from"]),boxes.get(ar["to"])
        return (not ar.get("lock_path",False),idx not in early,not(a and b and a["lane"]==b["lane"]) if not early else False,idx)
    order = sorted(enumerate(arrows),key=priority)
    for index,ar in order:
        name = f"{ar['from']} -> {ar['to']}"
        if ar["from"] not in boxes or ar["to"] not in boxes:
            raise ValueError(f"{name} 节点不存在")
        a,b = boxes[ar["from"]],boxes[ar["to"]]
        original = ar.get("path")
        def inside(points):
            return all(lanes[0]<x<lanes[-1] and top<y<bottom for x,y in points)
        if ar.get("lock_path") and not original:
            raise ValueError(f"{name} 指定锁定路径时必须填写 path")
        if original and not inside(original):
            raise ValueError(f"{name} 拐点越界，请调整路径或画布")
        best = reason = None
        for idx,raw in enumerate(candidates(a,b,original)):
            if idx and ar.get("lock_path"):
                break
            try:
                pts = route(a,b,raw)
                if not inside(pts):
                    raise ValueError("路径越界")
                rank = score(pts)
            except ValueError as exc:
                if idx==0:
                    reason = str(exc)
                continue
            if best is None or rank<best[0]:
                best = rank,pts,idx
            if idx==0 and not rank[0]:
                break
        if best is None:
            raise ValueError(f"{name} 无安全路径，{reason}，请拉开节点或调整拐点")
        rank,pts,idx = best
        if idx:
            changes.append(name)
        if rank[0]:
            conflicts.append(index)
            warnings.append(f"{name} 有 {rank[0]} 处交叉，请核对走向")
        routes.append((index,pts))
        used.extend(segments(pts))
    result = [pts for _,pts in sorted(routes)], changes, warnings
    if conflicts and not early:
        for priority_set in (conflicts,[-1]):
            try:
                retry = plan_routes(arrows,boxes,lanes,top,bottom,arrow_size,priority_set)
                if len(retry[2]) < len(result[2]):
                    result = retry
                if not result[2]:
                    break
            except ValueError:
                continue
    return result


def render_swimlane(spec, out_path=None, *, layout=None):
    """根据 spec 渲染泳道图，保存到 out_path（或临时文件），返回路径。"""
    cfg = dict(DEFAULTS)
    cfg.update(spec.get("config") or {})

    # 颜色统一为 tuple
    for k in ("bg", "line_bg", "lane_bg", "lane_header_bg",
              "line", "dark", "sub", "lane_border", "lane_divider",
              "manual_fill"):
        if k in cfg and isinstance(cfg[k], str):
            cfg[k] = _color_from_str(cfg[k])

    SCALE = int(cfg.get("scale", 4))
    if SCALE < 1:
        SCALE = 1

    content = [spec.get("title",""),*spec["lanes"],*spec.get("footer",[])]
    for obj in [*spec["nodes"],*spec.get("arrows",[])]:
        for key in ("text","sub","sync","note"):
            if obj.get(key):
                content.extend(obj[key] if isinstance(obj[key],list) else [obj[key]])
    chars = {ch for ch in "".join(content) if "一"<=ch<="鿿"}
    for font_path in cfg["font_candidates"]:
        if not os.path.isfile(font_path):
            continue
        try:
            test = ImageFont.truetype(font_path,20)
            missing = bytes(test.getmask(chr(0x10ffff)))
            if all(bytes(test.getmask(ch))!=missing for ch in chars):
                break
        except OSError:
            continue
    else:
        raise ValueError("缺少可用字体，请通过 config.font_candidates 指定覆盖图中文字的字体")

    def font(sz):
        actual = int(sz * SCALE)
        if font_path:
            return ImageFont.truetype(font_path, actual)
        return ImageFont.load_default()

    title_f = font(cfg["title_size"])
    lane_f = font(cfg["lane_size"])
    node_f = font(cfg["node_size"])
    sub_f = font(cfg["sub_size"])
    label_f = font(cfg["label_size"])

    lanes = spec["lanes"]
    nodes = spec["nodes"]
    arrows = spec.get("arrows", [])
    title = spec.get("title", "")
    n = len(lanes)

    if not n or len({nd["id"] for nd in nodes})!=len(nodes):
        raise ValueError("泳道为空或节点编号重复")
    W = cfg["width"]
    M = cfg["margin"]
    BW = cfg["border_w"]
    lane_w = (W - 2 * M) / n
    lx = [M + i * lane_w for i in range(n + 1)]
    lane_cx = [(lx[i] + lx[i + 1]) / 2 for i in range(n)]
    HY = cfg["header_y"]
    HH = cfg["lane_header_h"]
    BY = HY + HH
    NW = cfg["node_w"]

    # ── 文字测量（用超采样字体，宽度比较也用超采样值，结果一致）──
    def text_w(txt, f):
        bb = d.textbbox((0, 0), txt, font=f)
        return bb[2] - bb[0], bb[3] - bb[1]

    def ink(txt, f):
        # 字体的原点含上下留白，按实际可见笔画定位。
        mask, (x, y) = f.getmask2(txt, mode="L")
        a, b, c, e = mask.getbbox() or (0, 0, 0, 0)
        return x+a, y+b, x+c, y+e

    def ctext(cx, cy, txt, f, fill):
        l, t, r, b = ink(txt, f)
        if layout is not None and f != label_f:
            w,h = (r-l)/SCALE,(b-t)/SCALE
            layout.setdefault("text",[]).append((txt,cx-w/2,cy-h/2,cx+w/2,cy+h/2))
        d.text((round(cx*SCALE-(l+r)/2), round(cy*SCALE-(t+b)/2)),
               txt, font=f, fill=fill)

    def wrap(txt, f, max_w):
        """按像素宽度断行（逐字符，兼容中文无空格）。"""
        scaled_max = max_w * SCALE
        if not txt:
            return [""]
        lines, cur = [], ""
        for ch in txt:
            if ch == "\\n":
                lines.append(cur)
                cur = ""
                continue
            if f.getlength(cur + ch) <= scaled_max:
                cur += ch
            else:
                if cur:
                    lines.append(cur)
                cur = ch
        lines.append(cur)
        if len(lines)==2 and "\n" not in txt and len(lines[1])<=3:
            for i in range((len(txt)+1)//2,len(lines[0])):
                if f.getlength(txt[i:])<=scaled_max and not (txt[i-1:i+1].isascii() and txt[i-1:i+1].isalnum()):
                    return [txt[:i],txt[i:]]
        return lines

    def wrap_w(t):
        """按节点类型给出换行宽度。"""
        if t == "process":
            return NW - 40        # 两侧竖线占位
        if t == "decision":
            return min(160, NW * 0.72)  # 菱形内文字安全宽度
        return NW - 32

    # ── 计算节点盒子（需在创建画布前，用字体测量宽度）──
    # 注意：此时 d 尚未创建，wrap() 用到 d.textbbox —— 先创建一个临时画布
    _tmp_img = Image.new("RGB", (10, 10), cfg["bg"])
    d = ImageDraw.Draw(_tmp_img)

    for label in lanes:
        l,t,r,b = ink(label,lane_f)
        if r-l>(lane_w-8)*SCALE or b-t>(HH-4)*SCALE:
            raise ValueError(f"泳道标题过大 {label}，请加宽泳道或减小字号")
    if title:
        l,t,r,b = ink(title,title_f)
        if r-l>(W-2*M)*SCALE or b-t>(HY-2)*SCALE:
            raise ValueError("标题超出可用区域，请减小字号或增加 header_y")
    node_box = {}
    max_bottom = BY
    for nd in nodes:
        lane = nd["lane"]
        if not 0<=lane<n or nd["top"]<BY+3:
            raise ValueError(f"{nd['id']} 泳道或顶部位置无效")
        top = nd["top"]
        t = nd["type"]
        if t in ("start", "end"):
            h = 2 * cfg["ry"]
            cy = top + cfg["ry"]
            box = [lane_cx[lane] - cfg["rx"], cy - cfg["ry"],
                   lane_cx[lane] + cfg["rx"], cy + cfg["ry"]]
        elif t == "decision":
            main_lines = wrap(nd["text"], node_f, wrap_w(t))
            lines = list(main_lines)
            if nd.get("sub"):
                lines += wrap(nd["sub"], node_f, wrap_w(t))
            # 规范图例中判定为旋转正方形：高 ≈ 宽（NW），但更扁平以贴近蓝图画法
            h = max(len(lines) * 18 + 32, int(NW * 0.78))
            for i,line in enumerate(lines):
                l,t,r,b = ink(line,node_f)
                ratio = (r-l)/SCALE/NW
                if ratio>=.96:
                    raise ValueError("菱形过窄，请加宽节点")
                dy = abs(i-(len(lines)-1)/2)*max(20,cfg["node_size"]+4)
                h = max(h,math.ceil((2*dy+(b-t)/SCALE)/(.96-ratio)))
            box = [lane_cx[lane] - NW / 2, top, lane_cx[lane] + NW / 2, top + h]
            cy = top + h / 2
        else:
            main_lines = wrap(nd["text"], node_f, wrap_w(t))
            has_sub = bool(nd.get("sub"))
            rows = len(main_lines)
            extra = len(wrap(nd["sub"], sub_f, wrap_w(t))) if has_sub else 0
            h = (70 if has_sub else 40) + (rows-1)*max(18, cfg["node_size"]+2)
            h += max(0, extra-1)*max(16, cfg["sub_size"]+3)
            box = [lane_cx[lane] - NW / 2, top, lane_cx[lane] + NW / 2, top + h]
            cy = top + h / 2
        if box[0]<lx[lane]+5 or box[2]>lx[lane+1]-5:
            raise ValueError(f"{nd['id']} 节点跨泳道，请加宽画布")
        for key,other in node_box.items():
            if lane==other["lane"] and min(box[3],other["box"][3])>max(top,other["top"]):
                raise ValueError(f"{key} 与 {nd['id']} 节点重叠，请增大纵向间距")
        node_box[nd["id"]] = {
            **nd, "box": box, "cx": lane_cx[lane], "lane": lane,
            "top": top, "h": h, "cy": cy,
        }
        max_bottom = max(max_bottom, top + h)

    H = int(max_bottom + M + 210)

    # ── 创建超采样画布 ──
    img = Image.new("RGB", (int(W * SCALE), int(H * SCALE)), cfg["bg"])
    d = ImageDraw.Draw(img)

    # ── 泳道区域 ──
    # 蓝图风格：纯白底，仅细竖线分隔，无横向色带
    for i in range(n):
        x1 = lx[i] * SCALE
        x2 = lx[i + 1] * SCALE
        y1 = HY * SCALE
        y2 = H * SCALE
        # 泳道底色（纯白，与全局一致）
        d.rectangle([x1, y1, x2, y2],
                    fill=cfg["lane_bg"], outline=None)
        # 泳道外框
        d.rectangle([x1, y1, x2, y2],
                    fill=None, outline=cfg["lane_border"],
                    width=max(1, cfg["lane_border_w"] * SCALE))
    # 泳道表头底色（纯白，无填色带）
    for i in range(n):
        x1 = lx[i] * SCALE
        x2 = lx[i + 1] * SCALE
        d.rectangle([x1, HY * SCALE, x2, BY * SCALE],
                    fill=cfg["lane_header_bg"])
    # 泳道表头底线（弱化为细线，贴近蓝图）
    d.line([(M * SCALE, BY * SCALE - 1), ((W - M) * SCALE, BY * SCALE - 1)],
           fill=cfg["lane_divider"], width=max(1, cfg["lane_border_w"] * SCALE))
    # 泳道竖向分隔线
    for i in range(n + 1):
        d.line([(lx[i] * SCALE, HY * SCALE), (lx[i] * SCALE, H * SCALE)],
               fill=cfg["lane_border"], width=max(1, cfg["lane_border_w"] * SCALE))
    # 泳道标题文字
    for i in range(n):
        ctext(lane_cx[i], HY + HH / 2, lanes[i], lane_f, cfg["dark"])
    # 标题
    if title:
        ctext(W / 2, HY / 2, title, title_f, cfg["dark"])

    # ── 术语速查区 ──
    footer = spec.get("footer", [])
    if footer:
        y0 = (H - 185) * SCALE
        d.line([(M*SCALE, y0), ((W-M)*SCALE, y0)], fill=cfg["lane_divider"], width=max(1, cfg["lane_border_w"]*SCALE))
        ff = font(15)
        ctext(W/2, H-165, "术语速查", font(17), cfg["dark"])
        for i, line in enumerate(footer):
            ctext(W/2, H-135+i*28, line, ff, cfg["dark"])

    # ── 形状原语（坐标 ×SCALE）──
    def _sbox(box):
        return [int(v * SCALE) for v in box]

    def capsule(box, fill, outline, width=BW):
        """圆角胶囊（开始/结束）。"""
        sb = _sbox(box)
        r = (sb[3] - sb[1]) / 2
        d.rounded_rectangle(sb, radius=int(r), fill=fill,
                            outline=outline, width=int(width * SCALE))

    def rounded_rect(box, fill, outline, width=BW, radius=3):
        sb = _sbox(box)
        d.rounded_rectangle(sb, radius=int(radius * SCALE), fill=fill,
                            outline=outline, width=int(width * SCALE))

    def diamond(box, fill, outline, width=BW):
        sb = _sbox(box)
        x, y, x2, y2 = sb
        cx = (x + x2) / 2
        cy = (y + y2) / 2
        pts = [(cx, y), (x2, cy), (cx, y2), (x, cy)]
        d.polygon(pts, fill=fill, outline=outline)
        # 重画一遍外框加粗（polygon 的 outline 在旧 Pillow 上有时不渲染）
        d.line(pts + [pts[0]], fill=outline, width=int(width * SCALE))

    def doc_shape(box, fill, outline, width=BW, wave=9):
        """波浪底文档形（系统标识）：底部为平滑单弧下凹，中点最深、两端归零。"""
        sb = _sbox(box)
        x, y, x2, y2 = sb
        sw = wave * SCALE
        nn = 48  # 平滑曲线采样
        pts = [(x, y), (x2, y)]
        for i in range(nn + 1):
            t = i / nn
            px = x2 - (x2 - x) * t
            py = y2 - sw * 4 * t * (1 - t)   # 抛物线单弧
            pts.append((px, py))
        d.polygon(pts, fill=fill, outline=outline)
        # 重画外框
        d.line(pts + [pts[0]], fill=outline, width=int(width * SCALE))

    def paper_shape(box, fill, outline, width=BW, cut=22):
        """左上缺角矩形（手工单据/报表）。"""
        sb = _sbox(box)
        x, y, x2, y2 = sb
        sc = cut * SCALE
        pts = [(x + sc, y), (x2, y), (x2, y2), (x, y2), (x, y + sc)]
        d.polygon(pts, fill=fill, outline=outline)
        d.line(pts + [pts[0]], fill=outline, width=int(width * SCALE))

    def process_shape(box, fill, outline, width=BW, radius=6, gap=12):
        """预先定义的进程/子流程：圆角矩形 + 左右两侧各一条竖线。"""
        sb = _sbox(box)
        x, y, x2, y2 = sb
        sw = int(width * SCALE)
        d.rounded_rectangle(sb, radius=int(radius * SCALE), fill=fill,
                            outline=outline, width=sw)
        g = gap * SCALE
        d.line([(x + g, y + g), (x + g, y2 - g)], fill=outline, width=sw)
        d.line([(x2 - g, y + g), (x2 - g, y2 - g)], fill=outline, width=sw)

    # ── 节点内文字 ──
    def draw_node_text(cx, top, h, main_lines, sub,
                      color_main, color_sub, f_main, f_sub):
        bottom = top+h-(9 if t == "doc" else 0)
        small = wrap(sub, f_sub, ww) if sub else []
        rows = [(line, f_main, color_main) for line in main_lines]
        rows.extend((line, f_sub, color_sub) for line in small)
        heights = [(ink(line, f)[3]-ink(line, f)[1])/SCALE for line,f,_ in rows]
        gaps = [8 if i == len(main_lines) else 4 for i in range(1,len(rows))]
        y = (top+bottom-sum(heights)-sum(gaps))/2
        for (line,f,color), height,gap in zip(rows,heights,gaps+[0]):
            ctext(cx,y+height/2,line,f,color)
            y += height+gap

    def draw_decision_text(cx, top, h, lines, f, fill):
        lh = max(20, cfg["node_size"]+4)
        block_h = len(lines) * lh
        start = top + (h - block_h) / 2 + lh / 2
        for i, ln in enumerate(lines):
            ctext(cx, start + i * lh, ln, f, fill)

    # ── 画节点 ──
    for nd in nodes:
        b = node_box[nd["id"]]
        box = b["box"]
        cx = b["cx"]
        top = b["top"]
        h = b["h"]
        t = nd["type"]
        ww = wrap_w(t)
        fill = cfg["bg"]  # 默认白底
        ol = cfg["line"]
        if t in ("start", "end"):
            capsule(box, fill=fill, outline=ol)
            face = node_f
            size = cfg["node_size"]
            while text_w(nd["text"],face)[0] > (2*cfg["rx"]-24)*SCALE and size>11:
                size -= 1
                face = font(size)
            if text_w(nd["text"],face)[0] > (2*cfg["rx"]-24)*SCALE:
                raise ValueError(f"{nd['id']} 起止文字过长，请加宽胶囊")
            ctext(cx, b["cy"], nd["text"], face, cfg["dark"])
        elif t == "doc":
            doc_shape(box, fill=fill, outline=ol)
            draw_node_text(cx, top, h, wrap(nd["text"], node_f, ww),
                           nd.get("sub"), cfg["dark"], cfg["sub"],
                           node_f, sub_f)
        elif t == "paper":
            paper_shape(box, fill=fill, outline=ol)
            draw_node_text(cx, top, h, wrap(nd["text"], node_f, ww),
                           nd.get("sub"), cfg["dark"], cfg["sub"],
                           node_f, sub_f)
        elif t == "process":
            process_shape(box, fill=fill, outline=ol)
            draw_node_text(cx, top, h, wrap(nd["text"], node_f, ww),
                           nd.get("sub"), cfg["dark"], cfg["sub"],
                           node_f, sub_f)
        elif t == "decision":
            diamond(box, fill=fill, outline=ol)
            lines = wrap(nd["text"], node_f, ww)
            if nd.get("sub"):
                lines += wrap(nd["sub"], node_f, ww)
            draw_decision_text(cx, top, h, lines, node_f, cfg["dark"])
        elif t == "manual":
            # 人工处理：粉红填充 + 圆角矩形（蓝图风格）
            rounded_rect(box, fill=cfg["manual_fill"], outline=ol)
            draw_node_text(cx, top, h, wrap(nd["text"], node_f, ww),
                           nd.get("sub"), cfg["dark"], cfg["sub"],
                           node_f, sub_f)
        else:  # task（系统处理：白底圆角矩形）
            rounded_rect(box, fill=fill, outline=ol)
            draw_node_text(cx, top, h, wrap(nd["text"], node_f, ww),
                           nd.get("sub"), cfg["dark"], cfg["sub"],
                           node_f, sub_f)

    # ── 连线 ──
    def _dashed(p1, p2, color, width, dash=8, gap=5):
        """虚线（坐标已 ×SCALE）。"""
        x1, y1 = p1
        x2, y2 = p2
        dist = math.hypot(x2 - x1, y2 - y1)
        if dist < 1e-6:
            return
        ux, uy = (x2 - x1) / dist, (y2 - y1) / dist
        sd = dash * SCALE
        sg = gap * SCALE
        pos = 0.0
        while pos < dist:
            end = min(pos + sd, dist)
            d.line([(x1 + ux * pos, y1 + uy * pos),
                    (x1 + ux * end, y1 + uy * end)],
                   fill=color, width=width)
            pos = end + sg

    def line_seg(p1, p2, color=None, width=BW, dashed=False):
        """普通线段（无箭头），坐标为设计单位。"""
        color = color or cfg["line"]
        sp1 = (p1[0] * SCALE, p1[1] * SCALE)
        sp2 = (p2[0] * SCALE, p2[1] * SCALE)
        sw = int(width * SCALE)
        if dashed:
            _dashed(sp1, sp2, color, sw)
        else:
            d.line([sp1, sp2], fill=color, width=sw)

    def arrow(p1, p2, color=None, width=BW, dashed=False):
        """箭头（坐标为设计单位，内部 ×SCALE）。"""
        color = color or cfg["line"]
        sp1 = (p1[0] * SCALE, p1[1] * SCALE)
        sp2 = (p2[0] * SCALE, p2[1] * SCALE)
        sw = int(width * SCALE)
        if dashed:
            _dashed(sp1, sp2, color, sw)
        else:
            d.line([sp1, sp2], fill=color, width=sw)
        x1, y1 = sp1
        x2, y2 = sp2
        ang = math.atan2(y2 - y1, x2 - x1)
        sz = cfg.get("arrow_sz", 8) * SCALE  # 箭头尺寸（蓝图风格：小三角）
        spread = 0.4    # 箭头张开角度
        a1 = (x2 - sz * math.cos(ang - spread),
              y2 - sz * math.sin(ang - spread))
        a2 = (x2 - sz * math.cos(ang + spread),
              y2 - sz * math.sin(ang + spread))
        d.polygon([(x2, y2), a1, a2], fill=color)

    if layout is not None:
        layout["background"] = img.resize((int(W),int(H)),Image.LANCZOS)
    routes,changes,warnings = plan_routes(arrows,node_box,lx,BY,
        H-185 if footer else H,cfg["arrow_sz"])
    if layout is None:
        for name in changes:
            print("已改道",name,file=sys.stderr)
        for msg in warnings:
            print("需目检", msg, file=sys.stderr)
    if layout is not None:
        layout.update(changes=changes,warnings=warnings,nodes=node_box, routes=routes, lanes=lx, lane_w=lane_w)
    obstacles = [b["box"] for b in node_box.values()]
    for ar, pts in zip(arrows, routes):
        for i,(p,q) in enumerate(zip(pts,pts[1:])):
            draw = arrow if i == len(pts)-2 else line_seg
            draw(p,q,dashed=bool(ar.get("dashed")))
            obstacles.append((*map(min,p,q), *map(max,p,q)))

    def place(lines, pts, preferred=None):
        def distance(x,y,path):
            return min(math.hypot(max(l-u,u-r,0),f-v)
                       for h,f,l,r in segments(path)
                       for u,v in [(x,y) if h else (y,x)])
        w = max(text_w(line,label_f)[0] for line in lines)/SCALE
        lh = max(19,cfg["label_size"]+5)
        h = lh*len(lines)
        candidates = [preferred] if preferred else []
        for p,q in sorted(zip(pts,pts[1:]),key=lambda pair:
                          (pair[0][1]==pair[1][1], math.dist(*pair)),reverse=True):
            for f in (.5,.35,.65,.2,.8):
                x,y = (a+(b-a)*f for a,b in zip(p,q))
                if p[1]==q[1]:
                    candidates.extend([(x,y-h/2-5),(x,y+h/2+5)])
                else:
                    candidates.extend([(x+w/2+8,y),(x-w/2-8,y)])
        candidates.sort(key=lambda p:any(abs(p[0]-x)<w/2+3 for x in lx))
        for x,y in candidates:
            dist = distance(x,y,pts)
            if dist>max(w,h)/2+22:
                continue
            if any(other is not pts and distance(x,y,other)<=dist+2 for other in routes):
                continue
            l,t,r,b = x-w/2-3,y-h/2-2,x+w/2+3,y+h/2+2
            if l<M or r>W-M or t<BY or b>H: continue
            if any(l<=u and r>=a and t<=v and b>=c for a,c,u,v in obstacles): continue
            # 两泳道间的短连线可能没有足够空白，仅遮住字下的分隔线。
            if any(l<=divider<=r for divider in lx):
                d.rectangle(_sbox((l,t+2,r,b-2)),fill=cfg["lane_bg"])
            obstacles.append((l,t,r,b))
            for i,line in enumerate(lines):
                ctext(x,y+(i-(len(lines)-1)/2)*lh,line,label_f,cfg["sub"])
            return
        raise ValueError(f"{ar['from']} -> {ar['to']} 标注空间不足，请调整路径或间距 {lines}")

    for ar,pts in zip(arrows,routes):
        if ar.get("sync"):
            place([ar["sync"]],pts)
        note = ar.get("note")
        if note:
            lines = [note] if isinstance(note,str) else note
            preferred = None
            if "note_dx" in ar or "note_dy" in ar:
                A,B = node_box[ar["from"]],node_box[ar["to"]]
                preferred = (B["cx"]+ar.get("note_dx",135)+max(text_w(l,label_f)[0] for l in lines)/SCALE/2,
                             (A["cy"]+B["cy"])/2+ar.get("note_dy",-9)+len(lines)*9.5)
            place(lines,pts,preferred)

    if SCALE > 1:
        img = img.resize((int(W), int(H)), Image.LANCZOS)

    if layout is not None and out_path is None:
        return img
    if out_path is None:
        fd, out_path = tempfile.mkstemp(suffix=".png")
        os.close(fd)
    img.save(out_path, "PNG")
    return out_path


def _color_from_str(s):
    """'#rrggbb' → (r, g, b)"""
    s = s.strip().lstrip("#")
    if len(s) == 6:
        return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
    if len(s) == 3:
        return tuple(int(c * 2, 16) for c in s)
    return (255, 255, 255)


EXAMPLE_SPEC = {
    "title": "退货业务流程图",
    "lanes": ["外部平台", "业务 ERP", "财务 ERP"],
    "nodes": [
        {"id": "start", "lane": 0, "type": "start",    "text": "开始",               "top": 140},
        {"id": "apply", "lane": 0, "type": "task",     "text": "买家申请退货",        "top": 250},
        {"id": "sign",  "lane": 1, "type": "paper",    "text": "退货签收单",          "top": 250},
        {"id": "so",    "lane": 1, "type": "doc",      "text": "售后订单",            "top": 400},
        {"id": "cost",  "lane": 1, "type": "task",     "text": "成本计价",
         "sub": "（记录退货成本）",                                             "top": 560},
        {"id": "sr",    "lane": 2, "type": "doc",      "text": "销售退货单",
         "sub": "（财务冲账）",                                                 "top": 560},
        {"id": "dec",   "lane": 2, "type": "decision", "text": "确认不可售",
         "sub": "进行报废",                                                     "top": 760},
        {"id": "alloc", "lane": 2, "type": "doc",      "text": "直接调拨单",
         "sub": "（不可售→报废仓）",                                            "top": 1050},
        {"id": "out",   "lane": 2, "type": "doc",      "text": "其他出库单",
         "sub": "（报废仓清理）",                                                "top": 1200},
        {"id": "end",   "lane": 2, "type": "end",      "text": "结束",                "top": 1350},
    ],
    "arrows": [
        {"from": "start", "to": "apply"},
        {"from": "apply", "to": "sign",  "sync": "同步"},
        {"from": "sign",  "to": "so"},
        {"from": "so",    "to": "cost"},
        {"from": "cost",  "to": "sr",    "sync": "同步"},
        {"from": "sr",    "to": "dec"},
        {"from": "dec",   "to": "alloc", "note": ["统一调拨", "至报废仓"]},
        {"from": "alloc", "to": "out"},
        {"from": "out",   "to": "end"},
    ],
}


DEMO_SPEC = {
    "title": "流程符号对照图例",
    "lanes": ["符号"],
    "nodes": [
        {"id": "s",  "lane": 0, "type": "start",    "text": "开始",            "top": 120},
        {"id": "t",  "lane": 0, "type": "task",     "text": "手工处理",         "top": 230},
        {"id": "d",  "lane": 0, "type": "doc",      "text": "系统标识",         "top": 350},
        {"id": "p",  "lane": 0, "type": "paper",    "text": "手工单据/报表",     "top": 480},
        {"id": "pr", "lane": 0, "type": "process",  "text": "预先定义的进程",    "top": 610},
        {"id": "dc", "lane": 0, "type": "decision", "text": "判定", "sub": "是/否", "top": 770},
        {"id": "e",  "lane": 0, "type": "end",      "text": "结束",            "top": 1080},
    ],
    "arrows": [
        {"from": "s",  "to": "t"},
        {"from": "t",  "to": "d"},
        {"from": "d",  "to": "p",  "dashed": True},
        {"from": "p",  "to": "pr"},
        {"from": "pr", "to": "dc", "note": ["引用", "连接线"]},
        {"from": "dc", "to": "e",  "note": ["是"]},
    ],
    "config": {"width": 800, "node_w": 260},
}


def main():
    import argparse
    parser = argparse.ArgumentParser(description="渲染泳道图 PNG")
    parser.add_argument("input", nargs="?", default="example",
                        help="JSON 规格文件路径，或 'example'/'demo' 使用内置示例")
    parser.add_argument("-o", "--output", required=True, help="输出 PNG 路径")
    args = parser.parse_args()

    if args.input == "example":
        spec = EXAMPLE_SPEC
    elif args.input == "demo":
        spec = DEMO_SPEC
    else:
        if not os.path.exists(args.input):
            print(f"错误：规格文件不存在 {args.input}")
            sys.exit(1)
        with open(args.input, "r", encoding="utf-8-sig") as f:
            spec = json.load(f)

    try:
        out = render_swimlane(spec, args.output)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"已保存：{out} ({os.path.getsize(out)} bytes)")


if __name__ == "__main__":
    main()
