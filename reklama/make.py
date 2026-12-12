"""Mezon reklama videosi: config -> animatsiya + musiqa (+ ovoz) -> MP4.

python3 make.py CONFIG.json OUT.mp4 [--voice VOICE.mp3] [--work DIR] [--stills]

--stills : faqat har sahnadan bitta kadr (tekshirish uchun) chiqaradi, video render qilmaydi.
--voice  : diktor ovozi. Ovoz pauzalar bo'yicha 7 gapga bo'linadi va har biri o'z sahnasiga qo'yiladi.
"""
import sys, os, json, tempfile, shutil, subprocess, base64, asyncio, argparse, re

HERE = os.path.dirname(os.path.abspath(__file__))
FPS = 30


def sh(cmd):
    subprocess.run(cmd, check=True)


async def render(work, cfg, stills):
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        chrome = shutil.which("google-chrome") or shutil.which("chromium")
        b = await pw.chromium.launch(executable_path=chrome, args=["--no-sandbox"]) if chrome else await pw.chromium.launch()
        pg = await b.new_page(viewport={"width": 1080, "height": 1920})
        from pathlib import Path
        await pg.goto(Path(work, "scene.html").as_uri())
        await pg.evaluate("window.ready")
        D = cfg["durations"]
        grab = "document.getElementById('c').toDataURL('image/jpeg',0.92)"
        if stills:
            # moments with the most on screen
            pick = [D[0] - 0.7, D[1] - 0.6, 2.2, D[3] - 1.5, D[4] - 1.5, D[5] - 0.4, D[6] - 2.5]
            for si, t in enumerate(pick):
                d = await pg.evaluate(f"(draw({si},{t}), {grab})")
                open(f"{work}/still_{si}.jpg", "wb").write(base64.b64decode(d.split(",")[1]))
        else:
            for si, dur in enumerate(D):
                n = round(dur * FPS)
                tmp = f"{work}/part{si}.tmp.mp4"
                ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS),
                                       "-c:v", "mjpeg", "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                                       "-pix_fmt", "yuv420p", "-r", str(FPS), tmp], stdin=subprocess.PIPE)
                for f in range(n):
                    d = await pg.evaluate(f"(draw({si},{f / FPS}), {grab})")
                    ff.stdin.write(base64.b64decode(d.split(",")[1]))
                ff.stdin.close()
                if ff.wait() != 0:
                    raise SystemExit(f"scene {si} encode failed")
                os.rename(tmp, f"{work}/part{si}.mp4")
                print("sahna", si + 1, "tayyor", flush=True)
        await b.close()


def voice_segments(voice, n):
    """Return n (start,end) speech segments split at the n-1 longest pauses."""
    dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", voice]))
    for thr in (-38, -35, -42, -32, -45):
        out = subprocess.run(["ffmpeg", "-hide_banner", "-i", voice, "-af", f"silencedetect=noise={thr}dB:d=0.18", "-f", "null", "-"],
                             capture_output=True, text=True).stderr
        st = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", out)]
        en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", out)]
        sil = [(a, b) for a, b in zip(st, en) if a > 0.3 and b < dur - 0.3]
        if len(sil) >= n - 1:
            break
    if len(sil) < n - 1:
        raise SystemExit(f"Ovozda {n - 1} ta pauza topilmadi ({len(sil)} ta). Gaplar orasida '...' bilan pauza qilib qayta yarating.")
    sil = sorted(sorted(sil, key=lambda p: p[0] - p[1])[:n - 1])  # longest pauses, in time order
    bounds = [0.0] + [x for p in sil for x in p] + [dur]
    return [(max(0, bounds[2 * i] - 0.05), min(dur, bounds[2 * i + 1] + 0.06)) for i in range(n)]


def build_voice(voice, D, work):
    ST = [sum(D[:i]) for i in range(len(D))]
    segs = voice_segments(voice, len(D))
    # each line starts a little after its scene starts and must end before the next line's slot
    lead = [0.3, 0.1, 0.4, 0.3, 0.3, 0.2, 0.5]
    fc = []
    for i, (a, b) in enumerate(segs):
        start = ST[i] + lead[i]
        nxt = (ST[i + 1] + lead[i + 1]) if i + 1 < len(D) else sum(D) - 0.6
        room = nxt - start - 0.2
        L = b - a
        sp = 1.0
        if L > room:
            sp = min(L / room, 1.15)
            start = max(ST[i] + 0.05, start - max(0, L / sp - room))
        tempo = f",atempo={sp:.3f}" if sp > 1.001 else ""
        d = L / sp
        fc.append(f"[0:a]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS{tempo},afade=t=in:d=0.04,"
                  f"afade=t=out:st={max(0, d - 0.08):.3f}:d=0.08,adelay={int(start * 1000)}|{int(start * 1000)}[v{i}]")
        print(f"gap {i + 1}: {L:.2f}s, {start:.2f}s da, tezlik x{sp:.2f}")
    tot = sum(D)
    fc.append("".join(f"[v{i}]" for i in range(len(D))) + f"amix=inputs={len(D)}:normalize=0,apad=whole_dur={tot},atrim=0:{tot},"
              "highpass=f=80,equalizer=f=3000:t=q:w=1.2:g=2.5,equalizer=f=250:t=q:w=1:g=-2,"
              "acompressor=threshold=-20dB:ratio=3:attack=5:release=120:makeup=2,aresample=44100,aformat=channel_layouts=stereo[voice]")
    sh(["ffmpeg", "-y", "-loglevel", "error", "-i", voice, "-filter_complex", ";".join(fc), "-map", "[voice]", f"{work}/voice_track.wav"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config"); ap.add_argument("out")
    ap.add_argument("--voice"); ap.add_argument("--work", default=os.path.join(tempfile.gettempdir(), "mezon_work")); ap.add_argument("--stills", action="store_true")
    a = ap.parse_args()
    cfg = json.load(open(a.config))
    assert len(cfg["durations"]) == 7, "durations 7 ta bo'lishi kerak"
    work = os.path.abspath(a.work); os.makedirs(work, exist_ok=True)
    shutil.copy(f"{HERE}/scene.html", f"{work}/scene.html")
    shutil.copy(f"{HERE}/fonts.css", f"{work}/fonts.css")
    shutil.copytree(f"{HERE}/fonts", f"{work}/fonts", dirs_exist_ok=True)
    open(f"{work}/config.js", "w").write("window.CFG=" + json.dumps(cfg, ensure_ascii=False) + ";")
    asyncio.run(render(work, cfg, a.stills))
    from pathlib import Path
    if a.stills:
        print("kadrlar:", work); return
    open(f"{work}/list.txt", "w").write("".join(f"file '{Path(work, f'part{i}.mp4').as_posix()}'\n" for i in range(7)))
    sh(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", f"{work}/list.txt", "-c", "copy", f"{work}/video_only.mp4"])
    sh([sys.executable, f"{HERE}/music.py", a.config, f"{work}/music.wav"])
    tot = str(sum(cfg["durations"]))
    if a.voice:
        build_voice(a.voice, cfg["durations"], work)
        fc = ("[1:a]volume=-9dB[mus];[0:a]asplit=2[v][sc];[mus][sc]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=350[duck];"
              "[duck][v]amix=inputs=2:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=9[out]")
        sh(["ffmpeg", "-y", "-loglevel", "error", "-i", f"{work}/voice_track.wav", "-i", f"{work}/music.wav", "-filter_complex", fc,
            "-map", "[out]", "-ar", "44100", "-t", tot, f"{work}/final_audio.wav"])
    else:
        sh(["ffmpeg", "-y", "-loglevel", "error", "-i", f"{work}/music.wav", "-af", "loudnorm=I=-14:TP=-1.5", "-ar", "44100", "-t", tot, f"{work}/final_audio.wav"])
    tmp = a.out + ".tmp.mp4"
    sh(["ffmpeg", "-y", "-loglevel", "error", "-i", f"{work}/video_only.mp4", "-i", f"{work}/final_audio.wav", "-map", "0:v", "-map", "1:a",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", tmp])
    os.rename(tmp, a.out)
    print("TAYYOR:", a.out)


if __name__ == "__main__":
    main()
