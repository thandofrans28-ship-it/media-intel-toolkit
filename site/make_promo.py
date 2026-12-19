# Original promo: Pillow slides + espeak-ng voice + FFmpeg. 1080x1920, ~22 s. No third-party footage, fonts from the OS.
from PIL import Image, ImageDraw, ImageFont
import subprocess, glob
W, H = 1080, 1920
F = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FR = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
slides = [
    ("326 uploads.", "159 unique files.", "Saved videos pile up. About half are copies or failed uploads, and you can't search what they say."),
    ("Hash it once.", "Never twice.", "mediaintel finds renamed copies and skips files it has already read."),
    ("Runs in 1 GB.", "2 h 40 min in 532 s.", "It picks the speech model that fits your memory and works in windows."),
    ("Reads the screen.", "Not just the voice.", "Repo names and captions come straight off the frames."),
    ("Search to the second.", "Every answer cited.", "Type a word, get the file and the moment it was said."),
    ("mediaintel", "Private by default.", "Your media never leaves your machine."),
]
voice = " ".join(f"{a} {b} {c}" for a, b, c in slides)
subprocess.run(["espeak-ng", "-s", "155", "-w", "voice.wav", voice], check=True)
dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", "voice.wav"], capture_output=True, text=True).stdout)
per = dur / len(slides)
def wrap(d, text, font, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=font) > width: lines.append(cur); cur = w
        else: cur = t
    return lines + [cur]
for i, (a, b, c) in enumerate(slides):
    im = Image.new("RGB", (W, H), (15, 18, 22) if i % 2 == 0 else (11, 110, 79))
    d = ImageDraw.Draw(im)
    big, mid, small = ImageFont.truetype(F, 104), ImageFont.truetype(F, 76), ImageFont.truetype(FR, 48)
    y = 640
    for line in wrap(d, a, big, 940): d.text((70, y), line, font=big, fill="white"); y += 124
    for line in wrap(d, b, mid, 940): d.text((70, y), line, font=mid, fill=(242, 183, 5)); y += 96
    y += 40
    for line in wrap(d, c, small, 940): d.text((70, y), line, font=small, fill=(220, 225, 230)); y += 64
    d.rectangle([70, 1700, 70 + int(940 * (i + 1) / len(slides)), 1712], fill=(242, 183, 5))
    im.save(f"s{i}.png")
with open("list.txt", "w") as f:
    for i in range(len(slides)):
        f.write(f"file 's{i}.png'\nduration {per:.3f}\n")
    f.write(f"file 's{len(slides)-1}.png'\n")
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-i", "list.txt", "-i", "voice.wav", "-vf", "fps=30,format=yuv420p",
                "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-c:a", "aac", "-b:a", "128k", "-shortest", "promo.mp4"], check=True)
print("duration", round(dur, 1))
