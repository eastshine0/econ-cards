import json, sys, subprocess
from playwright.sync_api import sync_playwright

# 릴스 v2 (2026-12-22): 한 화면에 큰 글자 하나 + 천천히 확대되는 움직임 + 배경 비트.
# 무음·정지 화면 슬라이드는 첫 1초에 넘겨져서 노출이 안 되므로 바꿈.
d = json.load(open(sys.argv[1], encoding="utf-8"))
m, dt, r = d.get("market", "KR").lower(), d["date"], d["reel"]
ACC = "#ff3b3b" if m == "kr" else "#2f6bff"
BG = "#f3f5fa" if m == "kr" else "#0d1117"
FG = "#111827" if m == "kr" else "#e6edf3"
EM = ACC if m == "kr" else "#ff5a5a"  # 미국장도 상승=빨강, 하락=파랑(한국식)
SUBC = "#4b5563" if m == "kr" else "#9aa4b2"
MK = "국장" if m == "kr" else "미국장"
DL = f"{dt[4:6]}.{dt[6:8]}"
CTA = r.get("cta") or "매일 장마감 후<br><em>3줄</em>로 정리해요"
beats = r["beats"][:3]
CSS = f"""*{{margin:0;padding:0;box-sizing:border-box}}
body{{width:1080px;height:1920px;font-family:'Noto Sans CJK KR','Noto Color Emoji',sans-serif;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;padding:0 70px;letter-spacing:-2px;word-break:keep-all}}
em{{font-style:normal;color:{EM}}} em.b{{color:#2f6bff}}
.chip{{position:absolute;top:170px;left:0;right:0;font-size:40px;font-weight:700;letter-spacing:0}}
.chip span{{padding:12px 30px;border-radius:40px}}
.foot{{position:absolute;bottom:230px;left:0;right:0;font-size:38px;font-weight:700;letter-spacing:0}}
.dots{{position:absolute;bottom:320px;left:0;right:0;display:flex;justify-content:center;gap:18px}}
.dots i{{width:22px;height:22px;border-radius:11px;background:#c9ced8}} .dots i.on{{background:{ACC};width:60px}}"""

def page(inner, bg, fg):
    return f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}\nbody{{background:{bg};color:{fg}}}</style></head><body>{inner}</body></html>"

def dots(k):
    return "<div class='dots'>" + "".join(f"<i class='{'on' if j == k else ''}'></i>" for j in range(len(beats))) + "</div>"

frames = []  # (html, seconds, motion)
frames.append((page(f"""<div class='chip'><span style='background:#ffffff33;color:#fff'>📈 {DL} {MK} 마감</span></div>
<style>body em,body em.b{{color:#ffe14d}}</style>
<div style='font-size:132px;font-weight:900;line-height:1.18;color:#fff'>{r['hook']}</div>
<div class='foot' style='color:#ffffffcc'>끝까지 보면 이유가 나와요 👇</div>""", ACC, "#fff"), 2.2, "punch"))
for k, b in enumerate(beats):
    frames.append((page(f"""<div class='chip'><span style='background:{ACC}1f;color:{ACC}'>{b['tag']}</span></div>
<div style='font-size:124px;font-weight:900;line-height:1.2'>{b['big']}</div>
<div style='margin-top:48px;font-size:54px;font-weight:700;line-height:1.4;color:{SUBC};letter-spacing:-1px'>{b.get('sub','')}</div>
{dots(k)}<div class='foot' style='color:{ACC}'>@econ.gongbubang</div>""", BG, FG), 2.5, "drift"))
frames.append((page(f"""<div style='font-size:110px;font-weight:900;line-height:1.25'>{CTA}</div>
<div style='margin-top:60px;font-size:52px;font-weight:700;color:#fff;background:{ACC};padding:26px 56px;border-radius:70px;letter-spacing:-1px'>팔로우 @econ.gongbubang</div>
<div style='margin-top:36px;font-size:40px;font-weight:600;color:{SUBC};letter-spacing:0'>전체 종목은 오늘 카드뉴스에 📌</div>""", BG, FG), 2.0, "still"))

pngs = []
with sync_playwright() as p:
    br = p.chromium.launch(); pg = br.new_page(viewport={"width": 1080, "height": 1920})
    for i, (h, _, _) in enumerate(frames):
        pg.set_content(h); pg.wait_for_timeout(300)
        out = f"{m}_reel{i+1}_{dt}.png"; pg.screenshot(path=out); pngs.append(out); print(out)
    br.close()

FPS = 30
total = sum(s for _, s, _ in frames)
args, fc = ["ffmpeg", "-loglevel", "error", "-y"], []
for i, (png, (_, sec, mo)) in enumerate(zip(pngs, frames)):
    args += ["-framerate", str(FPS), "-loop", "1", "-t", str(sec), "-i", png]
    n = int(sec * FPS)
    z = {"punch": f"if(lt(on,8),1.14-0.14*on/8,1)", "drift": f"1+0.05*on/{n}", "still": "1"}[mo]
    fc.append(f"[{i}]scale=2160:-1,zoompan=z='{z}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s=1080x1920:fps={FPS}[v{i}]")
B = 0.6  # 100 BPM
KICK = f"0.55*sin(2*PI*(45+90*exp(-25*mod(t,{B})))*mod(t,{B}))*exp(-7*mod(t,{B}))"
HAT = f"0.08*(random(0)*2-1)*exp(-45*mod(t+0.3,{B}))"
def ch(a, b, c): return f"0.045*(sin(2*PI*{a}*t)+sin(2*PI*{b}*t)+sin(2*PI*{c}*t))"
PAD = (f"if(lt(mod(t,9.6),2.4),{ch(220,261.63,329.63)},if(lt(mod(t,9.6),4.8),{ch(174.61,220,261.63)},"
       f"if(lt(mod(t,9.6),7.2),{ch(261.63,329.63,392)},{ch(196,246.94,293.66)})))*(0.75+0.25*sin(2*PI*t/{B}))")
EX = f"{KICK}+{HAT}+{PAD}"
ai = len(pngs)
args += ["-f", "lavfi", "-t", f"{total:.2f}", "-i", f"aevalsrc=exprs='{EX}|{EX}':s=44100"]
fc.append("".join(f"[v{i}]" for i in range(ai)) + f"concat=n={ai}:v=1:a=0,format=yuv420p[v]")
fc.append(f"[{ai}]afade=t=in:d=0.2,afade=t=out:st={total-0.6:.2f}:d=0.6,alimiter=limit=0.9[a]")
mp4 = f"{m}_reel_{dt}.mp4"
args += ["-filter_complex", ";".join(fc), "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "medium",
         "-crf", "20", "-r", str(FPS), "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart", mp4]
subprocess.run(args, check=True)
print(mp4)
