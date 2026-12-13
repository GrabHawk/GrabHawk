"""Writes the Windows right-click menu into GrabHawk.iss (between the CONTEXT MENU markers).

Right-click a video, song, picture, caption file or document in File Explorer > GrabHawk >
"Convert with GrabHawk..." (opens the Convert page with the file) or "Convert to MP3" and the like (converts at once,
the new file goes next to the old one). Run it again after changing the lists below:  python packaging/make_context_menu.py
Windows 11 shows this menu under "Show more options".
"""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ISS = os.path.join(HERE, "GrabHawk.iss")

VIDEO = ["mp4", "mkv", "webm", "mov", "avi", "wmv", "flv", "m4v", "mpg", "mpeg", "ts", "3gp", "mts", "m2ts", "vob", "ogv"]
AUDIO = ["mp3", "m4a", "wav", "flac", "opus", "ogg", "aac", "wma", "aiff", "ac3", "amr", "m4b"]
IMAGE = ["png", "jpg", "jpeg", "jfif", "webp", "bmp", "gif", "tif", "tiff", "ico", "avif"]
SUBS = ["srt", "vtt"]
WORD = ["doc", "docx", "odt", "rtf"]
SHEET = ["xls", "xlsx", "ods", "csv"]
SLIDE = ["ppt", "pptx", "odp"]
PDF = ["pdf"]
HEIC = ["heic", "heif"]
ARCHIVE = ["zip", "7z", "rar", "tar", "tgz"]
QUICK = {   # the one-click choices under each kind (the full list is on the Convert page)
    "video": ["MP4", "MP3", "GIF", "MKV", "WEBM", "M4A"],
    "audio": ["MP3", "M4A", "WAV", "FLAC", "OGG"],
    "image": ["JPG", "PNG", "WEBP", "PDF", "ICO"],
    "subs": ["SRT", "VTT", "TXT"],
    "word": ["PDF", "DOCX", "TXT"],
    "sheet": ["PDF", "XLSX", "CSV"],
    "slide": ["PDF", "PPTX"],
    "pdf": ["PNG", "JPG", "DOCX", "TXT"],
    "heic": ["JPG", "PNG"],
    "archive": ["FOLDER", "ZIP"],
}


def lines():
    out = ["; Right-click menu in File Explorer (made by packaging/make_context_menu.py)."]
    exe = '{app}\\{#MyAppExeName}'
    for kind, exts in (("video", VIDEO), ("audio", AUDIO), ("image", IMAGE), ("subs", SUBS), ("word", WORD), ("sheet", SHEET), ("slide", SLIDE), ("pdf", PDF), ("heic", HEIC), ("archive", ARCHIVE)):
        for ext in exts:
            key = f"Software\\Classes\\SystemFileAssociations\\.{ext}\\shell\\GrabHawk"
            base = f'Root: HKA; Subkey: "{key}"; Tasks: contextmenu'
            # the menu from before the rename (OmniGrab) is taken away, so it is not shown twice
            out.append(f'Root: HKA; Subkey: "Software\\Classes\\SystemFileAssociations\\.{ext}\\shell\\OmniGrab"; ValueType: none; Flags: deletekey')
            out.append(f'{base}; ValueType: string; ValueName: "MUIVerb"; ValueData: "GrabHawk"; Flags: uninsdeletekey')
            out.append(f'{base}; ValueType: string; ValueName: "Icon"; ValueData: "{exe},0"')
            out.append(f'{base}; ValueType: string; ValueName: "SubCommands"; ValueData: ""')
            sub = f'Root: HKA; Subkey: "{key}\\shell\\01open'
            out.append(f'{sub}"; Tasks: contextmenu; ValueType: string; ValueName: "MUIVerb"; ValueData: "Convert with GrabHawk..."')
            out.append(f'{sub}\\command"; Tasks: contextmenu; ValueType: string; ValueName: ""; ValueData: """{exe}"" --open ""%1"""')
            for i, fmt in enumerate(f for f in QUICK[kind] if f.lower() != ext and not (ext in ("jpg", "jpeg", "jfif") and f == "JPG") and not (ext in ("tif", "tiff") and f == "TIFF")):
                sk = f'Root: HKA; Subkey: "{key}\\shell\\{i + 2:02d}{fmt.lower()}'
                out.append(f'{sk}"; Tasks: contextmenu; ValueType: string; ValueName: "MUIVerb"; ValueData: "{"Unpack to a folder" if fmt == "FOLDER" else "Convert to " + fmt}"')
                out.append(f'{sk}\\command"; Tasks: contextmenu; ValueType: string; ValueName: ""; ValueData: """{exe}"" --convert {fmt} ""%1"""')
    return out


def main():
    with open(ISS, "r", encoding="utf-8") as f:
        iss = f.read()
    block = "; ---- CONTEXT MENU START\n" + "\n".join(lines()) + "\n; ---- CONTEXT MENU END"
    if "; ---- CONTEXT MENU START" in iss:
        iss = re.sub(r"; ---- CONTEXT MENU START.*?; ---- CONTEXT MENU END", lambda m: block, iss, flags=re.S)
    else:
        iss = iss.replace("[Icons]", "[Registry]\n" + block + "\n\n[Icons]", 1)
    with open(ISS, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(iss.replace("\r\n", "\n"))
    print(f"Right-click menu written into {ISS}")


if __name__ == "__main__":
    main()
