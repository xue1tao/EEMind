"""Compose a subtitled screencast from the verified workbench captures and local narration."""
import argparse
from functools import lru_cache
import json
from math import ceil, pi, sin
import os
from pathlib import Path
import subprocess
import wave

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
ASSETS = BASE / "artifacts/demo65"
OUT = BASE / "artifacts/demo65/movie"
FONT = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
FPS = 24
WIDTH, HEIGHT = 1920, 1080
BW, BH = 1840, 840
INK, BLUE, MINT = "#0a1528", "#79a8ff", "#47e3c3"
WHITE, GRAY, RED = "#f3f7ff", "#a3b9d4", "#ff887b"

# Camera positions in CSS pixels: center X, top Y, width. Each click uses its recorded position.
CAMERA = {
    "start": ((720, 0, 1440),),
    "import": ((720, 192, 1350),),
    "review": ((838, 314, 1160),),
    "trace": ((838, 314, 1160), (838, 63, 1160)),
    "baseline": ((720, 249, 1110),),
    "compare": ((838, 156, 1160),),
    "diff": ((838, 395, 1160), (838, 66, 1160)),
    "locks": ((838, 65, 1160),),
    "solved": ((838, 161, 1160), (838, 300, 1160), (838, 60, 1160)),
    "exported": ((720, 178, 1440),),
    "switch": ((838, 160, 1160),),
    "unlock": ((838, 160, 1160),),
    "locked": ((838, 65, 1160),),
    "blocked": ((838, 65, 1160),),
    "diagnosis": ((720, 268, 1030),),
    "cases": ((720, 181, 1440),),
    "levels": ((838, 317, 1160),),
    "margin": ((720, 102, 925),),
    "power": ((838, 275, 1160),),
    "overload": ((720, 116, 841),),
    "missing": ((838, 315, 1160),),
    "judge": ((720, 0, 1440), (720, 195, 1440)),
}
# Positions of features shown before moving to the next operation.
CUES = {
    "start": (690, 442), "import": (692, 388), "review": (961, 418),
    "trace": (1060, 439), "baseline": (672, 367), "compare": (868, 344),
    "diff": (712, 492), "locks": (716, 514), "solved": (839, 520),
    "exported": (783, 675), "switch": (900, 237), "unlock": (853, 504),
    "locked": (716, 421), "blocked": (626, 205), "diagnosis": (751, 603),
    "cases": (104, 310), "levels": (1008, 420), "margin": (801, 317),
    "power": (874, 380), "overload": (835, 321), "missing": (1095, 760),
    "judge": (1258, 161),
}


@lru_cache(None)
def font(size, bold=False, mono=False):
    filename = ("consolab.ttf" if bold else "consola.ttf") if mono else ("msyhbd.ttc" if bold else "msyh.ttc")
    return ImageFont.truetype(str(FONT / filename), size)


def label(draw, x, y, text, size, color=WHITE, bold=False, anchor="lm", mono=False):
    draw.text((x, y), text, font=font(size, bold, mono), fill=color, anchor=anchor)


def ease(x):
    x = max(0, min(1, x))
    return x * x * (3 - 2 * x)


def blend(a, b, u):
    return tuple(round(x + (y-x)*u, 2) for x, y in zip(a, b))


def timecode(seconds):
    m, ms = divmod(round(seconds*1000), 60000)
    return f"{m//60:02}:{m%60:02}:{ms//1000:02},{ms%1000:03}"


def timeline():
    rows = json.loads((HERE / "story.json").read_text(encoding="utf8"))
    shots = json.loads((ASSETS / "shots.json").read_text(encoding="utf8"))
    if set(shots) != set(CAMERA):
        raise ValueError("Capture manifest does not match storyboard")
    subtitles, scenes = [], []
    rate, offset = 22050, 0
    with wave.open(str(ASSETS / "voice.wav"), "wb") as mix:
        mix.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        for i, (key, heading, line, *_) in enumerate(rows, 1):
            with wave.open(str(ASSETS / (key + ".wav")), "rb") as source:
                if source.getparams()[:3] != (1, 2, rate):
                    raise ValueError(key + " needs 22050 Hz mono 16-bit PCM")
                data = source.readframes(source.getnframes())
            frames = ceil((len(data)/(2*rate) + (0.95 if key == "end2" else 0.46))*FPS)
            samples = round((offset+frames)*rate/FPS) - round(offset*rate/FPS)
            initial = round(rate*0.18)
            mix.writeframes(bytes(initial*2) + data + bytes((samples-initial)*2-len(data)))
            subtitles.append(f"{i}\n{timecode(offset/FPS)} --> {timecode((offset+frames)/FPS-0.04)}\n{line}\n")
            scenes.append((key, heading, line, shots.get(key, {}).get("click"), offset, frames))
            offset += frames
    (OUT / "EEMind.srt").write_text("\n".join(subtitles), encoding="utf8")
    return scenes, offset


def circuit(draw, t, solved):
    # Original explanatory pin diagram, separate from the product captures.
    x1, x2 = 1238, 1682
    for x, name in [(x1,"MAIN  /  J1"),(x2,"COMM  /  J1")]:
        label(draw, x, 308, name, 25, GRAY, True, "mm", True)
    for i in range(4):
        y = 400+i*116
        other = 3-i if solved and i in (1, 2) else i
        y2 = 400+other*116
        color = MINT if i in (0, 3) or solved else RED
        points = []
        for j in range(101):
            u = j/100
            points.append((x1+(x2-x1)*u, y+(y2-y)*ease(u)))
        if i == 2:
            draw.line(points[12:88], fill=INK, width=19)
        draw.line(points, fill=color, width=5)
        f = (t/2.8+i/4) % 1
        px, py = points[round(f*100)]
        draw.ellipse((px-6,py-6,px+6,py+6), fill=WHITE)
        for x, align, sign in [(x1,"rm",-1),(x2,"lm",1)]:
            draw.ellipse((x-12,y-12,x+12,y+12),fill=INK,outline=color,width=5)
            name = ["GND","RX","TX","3V3"][i]
            label(draw,x+sign*37,y,f"{i+1}  {name}",29,color,True,align,True)


def title(frame, key, t):
    d = ImageDraw.Draw(frame)
    for x in range(55,1900,36):
        for y in range(128,946,36):
            d.ellipse((x,y,x+2,y+2),fill="#20344a")
    if key == "intro":
        x = int(105-40*(1-ease(t/0.7)))
        label(d,x,253,"EEMind",72,MINT,True)
        label(d,x,417,"主控改版后",102,WHITE,True)
        label(d,x,558,"旧线束还能用吗？",100,WHITE,True)
        label(d,x,733,"多板电气审查与智能线束生成",43,GRAY)
        label(d,x,832,"JLCEDA PRO     /     UART     /     2 BOARDS",26,BLUE,True,mono=True)
        circuit(d,t,False)
    else:
        label(d,100,230,"EEMind    /    评审复现",43,MINT,True)
        label(d,100,360,"离线运行 7 个案例",72,WHITE,True)
        d.rounded_rectangle((100,471,1035,582),18,fill="#152e49",outline="#2f5175",width=2)
        label(d,136,527,">",42,MINT,True,mono=True)
        label(d,196,527,"python -X utf8 -m tools.judge",41,WHITE,True,mono=True)
        label(d,100,657,"完整评审包可直接双击「一键验收.cmd」",36,WHITE,True)
        label(d,100,725,"指定连接器点对点求解  ·  不写回工程",33,GRAY)
        label(d,100,811,"github.com/xue1tao/EEMind",42,BLUE,True,mono=True)
        circuit(d,t,True)


def cursor(frame, x, y, t, click):
    d = ImageDraw.Draw(frame, "RGBA")
    r = 29+int(4*sin(4*t))
    d.ellipse((x-r,y-r,x+r,y+r),fill=(255,187,38,60),outline=(255,168,28,235),width=3)
    if click > 0:
        s = int(12+53*click)
        d.ellipse((x-s,y-s,x+s,y+s),outline=(255,170,35,int(255*(1-click))),width=6)
    poly=[(x+dx,y+dy) for dx,dy in [(0,0),(3,30),(10,23),(17,37),(24,33),(17,20),(29,19)]]
    d.polygon(poly,fill="#0b192d")
    d.line(poly+[poly[0]], fill="white", width=2)


def split_view(frame):
    d = ImageDraw.Draw(frame)
    for n,(key,header,y,h,c) in enumerate([("exported","可解   /   8 个文件",426,358,MINT),
                                            ("diagnosis","无解   /   4 个文件",513,177,RED)]):
        x = 132 + n*884
        label(d,x,165,header,37,c,True)
        with Image.open(ASSETS / (key+".png")) as src:
            clip = src.crop((720,round(y*1.5),1440,round((y+h)*1.5)))
            frame.paste(clip.resize((770,round(h*770/480))), (x,222))
    label(d,1016,599,"本轮不生成接线表或新清单",38,WHITE,True)
    label(d,1016,680,"wiring.csv    /    solved.json",32,GRAY,mono=True)


def render(scenes, total, preview):
    ffmpeg = os.environ.get("FFMPEG","ffmpeg")
    if not preview:
        args=[ffmpeg,"-hide_banner","-loglevel","error","-y","-f","rawvideo","-pix_fmt","rgb24",
              "-s","1920x1080","-r",str(FPS),"-i","pipe:0","-i",str(ASSETS/"voice.wav"),
              "-c:v","libx264","-crf","18","-preset","veryfast","-threads","6","-pix_fmt","yuv420p",
              "-af","loudnorm=I=-16:TP=-1.5:LRA=8","-ar","48000","-c:a","aac","-b:a","128k",
              "-movflags","+faststart",str(OUT/"EEMind.mp4")]
        encoder = subprocess.Popen(args,stdin=subprocess.PIPE)
    for key,heading,line,target,offset,frames in scenes:
        print(key, timecode(offset/FPS), flush=True)
        src = Image.open(ASSETS / (key+".png")).convert("RGB") if key in CAMERA else None
        base = Image.new("RGB",(WIDTH,HEIGHT),INK)
        d = ImageDraw.Draw(base)
        label(d,45,48,"EEMind",37,MINT,True)
        d.line((216,31,216,67),fill="#405676",width=2)
        label(d,248,49,heading,31,WHITE,True)
        label(d,1874,49,"嘉立创 EDA   /   工具生态赛道" if not src else "Windows 便携版    /    离线快照",26,GRAY,False,"rm")
        if d.textlength(line,font=font(42,True)) > 1810:
            raise ValueError(line)
        label(d,960,999,line,42,WHITE,True,"mm")
        previous, scaled, pair = None, None, None
        if key == "diagnosis":
            pair = base.copy()
            split_view(pair)
        for n in ([frames//3,frames-3] if preview else range(frames)):
            u, t = n/(frames-1), n/FPS
            img = base.copy()
            if not src:
                title(img,key,t)
            elif key == "diagnosis" and u >= 0.37:
                img = pair.copy()
            else:
                cams = CAMERA[key]
                cam = cams[0]
                if len(cams)==2:
                    cam = blend(cam,cams[1],ease((u-0.46)/0.29))
                elif len(cams)==3:
                    cam = blend(cam,cams[1],ease((u-0.22)/0.2))
                    cam = blend(cam,cams[2],ease((u-0.63)/0.2))
                cx,top,w = cam
                left = cx-w/2
                if previous != cam:
                    bounds = (left,top,left+w,top+w*BH/BW)
                    scaled = src.transform((BW,BH),Image.Transform.EXTENT,tuple(v*1.5 for v in bounds),
                                           resample=Image.Resampling.BILINEAR)
                    previous=cam
                img.paste(scaled,(40,94))
                if key in ("exported","diagnosis"):
                    y = 383 if key == "exported" else 470
                    label(ImageDraw.Draw(img),960,94+int((y-top)*BW/w),"本机保存路径已遮挡",
                          25,"#5b6c82",False,"mm")
                cue = CUES[key]
                dest = target or cue
                cx,cy = blend(cue,dest,ease((u-0.55)/0.34))
                px,py = 40+round((cx-left)*BW/w),94+round((cy-top)*BW/w)
                if 45 < px < 1860 and 98 < py < 910:
                    cursor(img,px,py,t,max(0,(u-0.92)/0.08) if target else 0)
            ImageDraw.Draw(img).rectangle((0,1072,int((offset+n+1)*WIDTH/total),1079),fill=MINT)
            if key=="intro" and n==frames//3:
                cover = img.copy()
                ImageDraw.Draw(cover).rectangle((0,948,1920,1080),fill=INK)
                cover.save(OUT/"cover.png")
            if preview:
                img.thumbnail((800,450))
                img.save(ASSETS/f"{key}-{int(u>0.8)}.jpg",quality=92)
            else:
                encoder.stdin.write(img.tobytes())
    if not preview:
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Video encoding failed")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--preview",action="store_true")
    OUT.mkdir(parents=True,exist_ok=True)
    render(*timeline(),parser.parse_args().preview)
