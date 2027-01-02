"""Offline 3D pose replay. Pillow only. All file creation runs as the operator."""
import hashlib
import io
import json
import math
import os
from pathlib import Path
import struct
import sys
from zipfile import ZipFile

KINDS = ("Penguin","Rocker","Hybrid","Gorilla")


def project(row):
    # Pose order in the pinned free-root twin. Millimetres, oblique projection.
    _,x,y,z,w,a,b,c = row[:8]
    def point(u,v,h,side):
        if side:
            i = 8 if side==-1 else 12
            angle = row[i+1]*side
            sn,cs = math.sin(angle),math.cos(angle)
            v,h = v*cs-h*sn, v*sn+h*cs+48.5-1000*row[i]
        X = (1-2*b*b-2*c*c)*u+2*(a*b-w*c)*v+2*(a*c+w*b)*h+x*1000
        Y = 2*(a*b+w*c)*u+(1-2*a*a-2*c*c)*v+2*(b*c-w*a)*h+y*1000
        Z = 2*(a*c-w*b)*u+2*(b*c+w*a)*v+(1-2*a*a-2*b*b)*h+z*1000
        Y -= 1000*y
        return .8*X+.6*Y, .18*X-.24*Y-.95*Z, .57*X-.76*Y+.30*Z
    return point


def draw(drawer, row, kind, x, y, font):
    point = project(row)
    faces = []
    def box(side,centre,half,rgb):
        vertices = [point(*(centre[i]+half[i]*(1 if n & (1<<i) else -1)
                            for i in range(3)),side) for n in range(8)]
        for indices,k in [((0,1,3,2),.61),((4,5,7,6),1.),((0,1,5,4),.9),
                          ((2,3,7,6),.7),((0,2,6,4),.66),((1,3,7,5),.78)]:
            pts = [vertices[i] for i in indices]
            faces.append((sum(v[2] for v in pts),[(x+u,y+v) for u,v,_ in pts],
                          tuple(int(k*n) for n in rgb)))
    box(0,(0,0,0),(44,25,87),(125,160,184))
    for side in (-1,1):
        box(side,(64.5*side,0,-48.5),(20,26,87.5),(220,230,244))
    for _,pts,color in sorted(faces):
        drawer.polygon(pts,fill=color,outline="#243c53")
    drawer.text((x-154,y-165),kind,fill="#61ecda",font=font)
    drawer.text((x-154,y+24),f"L {1000*row[8]:.1f} mm    R {1000*row[12]:.1f} mm",fill="#61ecda",font=font)
    drawer.text((x-154,y+45),f"{row[0]/1000:.2f}s   {row[21]:.1f} deg   {-row[24]:+.1f} mm",
                fill="white",font=font)


def render(raw, folder):
    from PIL import Image,ImageDraw,ImageFont
    with ZipFile(io.BytesIO(raw)) as z:
        receipt = json.loads(z.read("receipt.json"))
        rocker = receipt["owner"]["order"] == "PO-0008"
        stroke = rocker or receipt["owner"]["order"] == "PO-0007"
        plan = receipt["owner"]["plan"]
        manifest = z.read("manifest.json")
        if (hashlib.sha256(manifest).hexdigest()!=receipt["manifest"] or
                hashlib.sha256(z.read("cases.csv")).hexdigest()!=receipt["sha256"]):
            raise ValueError("Changed replay bundle")
        records = {}
        for key,(_,digest) in json.loads(manifest).items():
            if key.endswith(".f64") and key in z.namelist():
                data = z.read(key)
                if hashlib.sha256(data).hexdigest()!=digest:
                    raise ValueError("Changed pose trace")
                records[key] = list(struct.iter_unpack("<26d",data))
    if stroke:
        for name in ("history.jsonl","trials.csv"):
            with ZipFile(io.BytesIO(raw)) as archive:
                if hashlib.sha256(archive.read(name)).hexdigest()!=json.loads(manifest)[name][1]:
                    raise ValueError("Changed training ledger")
    font = ImageFont.load_default(size=15)
    def frames(falls):
        for gen in ([None] if falls else plan["checkpoints"]):
            clips = []
            kinds = (("Drive","Pulse") if falls else ("Drive","Pulse","Gorilla50","Rocker50")) if stroke else KINDS
            if rocker:
                kinds = ("Classic","Stride","Momentum","Bound","Freeform")
                if not falls:
                    kinds += ("Rocker50",)
            for kind in kinds:
                key = kind+("-peak.f64" if stroke else "-fall.f64") if falls else f"{kind}-{gen}-0-0-500.f64"
                rows = records.get(key,[])
                if falls and rows:
                    hit = next((i for i,r in enumerate(rows) if r[21]>=45),len(rows)-1)
                    if stroke:
                        hit = max(range(len(rows)),key=lambda i:rows[i][21])
                    rows = rows[max(0,hit-180):hit+160:10]
                else:
                    rows = rows[::(80 if stroke else 40)]
                clips.append(rows)
            last = max(map(len,clips))
            for frame in range(max(1,last)+5):
                image = Image.new("RGB",(1020 if rocker else 680,540),"#0c1a2a")
                pen = ImageDraw.Draw(image)
                title = "BLOOPERS   /   0.5x" if falls else f"GENERATION {gen}   /   2x"
                if stroke:
                    title = "PEAK TILT   /   0.5x" if falls else f"GENERATION {gen}   /   4x"
                pen.text((17,12),f"MIRA     /     RUN{receipt['owner']['source']}     /     {title}     /     SIMULATION",
                         fill="white",font=font)
                for j,clip in enumerate(clips):
                    x,y = 170+340*(j%2),202+248*(j//2) + (100 if stroke and falls else 0)
                    if rocker:
                        x,y = 170+340*(j%3),202+248*(j//3)
                    pen.line((x-155,y,x+155,y),fill="#456486")
                    if clip:
                        draw(pen,clip[min(frame,len(clip)-1)],kinds[j],x,y,font)
                    elif falls:
                        pen.text((x-135,y-80),kinds[j]+"   /   No training fall",font=font)
                    else:
                        raise ValueError("Missing checkpoint")
                yield image.quantize(64)
    for falls,name in [(False,"progress.gif"),(True,"bloopers.gif")]:
        stream = frames(falls)
        with (folder/name).open("xb") as dest:
            next(stream).save(dest,"GIF",save_all=True,append_images=stream,duration=100,loop=0)


if __name__ == "__main__":
    os.umask(0o077)
    run = int(sys.argv[1])
    order = "PO-0006"
    if sys.argv[2] in ("PO-0007","PO-0008"):
        order = sys.argv.pop(2)
    folder = Path.home()/"refactory-commissioning"/f"{order}-RUN{run}"
    data = sys.stdin.buffer.read()
    if sys.argv[2]=="report":
        folder.mkdir(mode=0o700)
        with (folder/"report.txt").open("xb") as f:
            f.write(data)
    elif sys.argv[2]=="reels":
        with (folder/"replays.zip").open("xb") as f:
            f.write(data)
        render(data,folder)
