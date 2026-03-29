import json
import logging
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import yt_dlp
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(Path(__file__).parent / ".env")

BASE_DIR = Path(__file__).parent
CONFIG_PATH = BASE_DIR / "config.json"
PROCESSED_PATH = BASE_DIR / "processed.json"
LOCK_PATH = BASE_DIR / "youtube-notes.lock"
LOG_PATH = BASE_DIR / "youtube-notes.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_PATH, encoding="utf-8"),
    ],
)
log = logging.getLogger(__name__)


def load_config():
    with open(CONFIG_PATH, encoding="utf-8") as f:
        config = json.load(f)
    if "PASTE" in config["playlist_url"]:
        log.error("Please set your playlist URL in config.json")
        sys.exit(1)
    return config


def load_processed():
    if PROCESSED_PATH.exists():
        with open(PROCESSED_PATH, encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def save_processed(processed_ids):
    tmp = PROCESSED_PATH.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sorted(processed_ids), f)
    tmp.replace(PROCESSED_PATH)


def sanitize_filename(title):
    name = re.sub(r'[<>:"/\\|?*]', "", title)
    name = name.strip(". ")
    return name[:200]


def get_playlist_videos(playlist_url):
    opts = {
        "extract_flat": True,
        "quiet": True,
        "no_warnings": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(playlist_url, download=False)

    videos = []
    for entry in info.get("entries", []):
        if entry and entry.get("id"):
            videos.append({"id": entry["id"], "title": entry.get("title", entry["id"])})
    return videos


def try_download_captions(video_id, output_path, lang="en"):
    with tempfile.TemporaryDirectory() as tmp_dir:
        sub_path = os.path.join(tmp_dir, "subs")
        opts = {
            "skip_download": True,
            "writesubtitles": True,
            "writeautomaticsub": True,
            "subtitleslangs": [lang],
            "subtitlesformat": "vtt",
            "outtmpl": sub_path,
            "quiet": True,
            "no_warnings": True,
        }
        url = f"https://www.youtube.com/watch?v={video_id}"
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])

        # Find the downloaded subtitle file
        vtt_file = None
        for f in Path(tmp_dir).glob("*.vtt"):
            vtt_file = f
            break

        if not vtt_file:
            return False

        text = vtt_file.read_text(encoding="utf-8")
        # Strip VTT headers, timestamps, and tags
        lines = []
        seen = set()
        for line in text.splitlines():
            if re.match(r"^WEBVTT", line) or re.match(r"^Kind:", line) or re.match(r"^Language:", line):
                continue
            if re.match(r"^\d{2}:\d{2}", line) or re.match(r"^$", line):
                continue
            if re.match(r"^NOTE", line):
                continue
            clean = re.sub(r"<[^>]+>", "", line).strip()
            if clean and clean not in seen:
                seen.add(clean)
                lines.append(clean)

        if not lines:
            return False

        output_path.write_text("\n".join(lines), encoding="utf-8")
        return True


def transcribe_with_whisper(video_id, output_path, model_name="base"):
    import whisper

    with tempfile.TemporaryDirectory() as tmp_dir:
        audio_path = os.path.join(tmp_dir, "audio.wav")
        opts = {
            "format": "bestaudio/best",
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "wav",
                    "preferredquality": "0",
                }
            ],
            "outtmpl": os.path.join(tmp_dir, "audio"),
            "quiet": True,
            "no_warnings": True,
        }
        url = f"https://www.youtube.com/watch?v={video_id}"
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])

        if not os.path.exists(audio_path):
            # yt-dlp may add extension differently
            for f in Path(tmp_dir).glob("audio.*"):
                audio_path = str(f)
                break

        log.info("Loading Whisper model '%s'...", model_name)
        model = whisper.load_model(model_name)
        log.info("Transcribing audio...")
        result = model.transcribe(audio_path)
        output_path.write_text(result["text"].strip(), encoding="utf-8")


SUMMARY_SYSTEM_PROMPT = """You are an expert at extracting value from educational and motivational content. Your job is to create a comprehensive, actionable summary that captures the full value of the video so the reader doesn't need to watch it.

Structure your summary exactly as follows:

## Key Takeaways
- List the 3-5 most important lessons or insights, each in one clear sentence.

## Detailed Notes
Break down the content into logical sections. For each section:
- Use a descriptive heading
- Summarize the key points, arguments, and examples
- Include any specific data, statistics, or quotes worth remembering

## Action Items
- List concrete, actionable steps the viewer can apply to their life immediately.
- Be specific — not "save money" but "set up an automatic transfer of X% of income to a separate account on payday."

## One-Line Summary
A single sentence capturing the core message of the entire video.

Rules:
- Be concise but don't lose important details or nuance.
- Preserve specific names, numbers, frameworks, and examples — these are the high-value parts.
- Write in clear, direct language. No filler."""


# gpt-4o-mini pricing per 1M tokens
MODEL_PRICING = {
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
    "gpt-4o": {"input": 2.50, "output": 10.00},
    "gpt-4.1-mini": {"input": 0.40, "output": 1.60},
    "gpt-4.1-nano": {"input": 0.10, "output": 0.40},
}


def summarize_transcript(transcript_text, title, model="gpt-4o-mini"):
    client = OpenAI()
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"Summarize this educational/motivational video transcript.\n\nVideo title: {title}\n\nTranscript:\n{transcript_text}",
            },
        ],
        temperature=0.3,
    )
    usage = response.usage
    return response.choices[0].message.content, usage.prompt_tokens, usage.completion_tokens


def log_cost(costs_path, date_str, video_title, model, input_tokens, output_tokens):
    import openpyxl

    pricing = MODEL_PRICING.get(model, {"input": 0.15, "output": 0.60})
    input_cost = (input_tokens / 1_000_000) * pricing["input"]
    output_cost = (output_tokens / 1_000_000) * pricing["output"]
    total_cost = input_cost + output_cost

    if costs_path.exists():
        wb = openpyxl.load_workbook(costs_path)
        ws = wb.active
    else:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "API Costs"
        ws.append(["Date", "Video Title", "Model", "Input Tokens", "Output Tokens", "Input Cost ($)", "Output Cost ($)", "Total Cost ($)"])
        # Style header
        for cell in ws[1]:
            cell.font = openpyxl.styles.Font(bold=True)

    ws.append([
        date_str,
        video_title,
        model,
        input_tokens,
        output_tokens,
        round(input_cost, 6),
        round(output_cost, 6),
        round(total_cost, 6),
    ])

    wb.save(costs_path)
    return total_cost


def acquire_lock():
    if LOCK_PATH.exists():
        log.warning("Lock file exists — another instance may be running. Exiting.")
        sys.exit(0)
    LOCK_PATH.write_text(str(os.getpid()))


def release_lock():
    LOCK_PATH.unlink(missing_ok=True)


def main():
    has_ffmpeg = shutil.which("ffmpeg") is not None
    if not has_ffmpeg:
        log.warning("ffmpeg not found on PATH. Whisper transcription won't work — only captions will be used.")

    acquire_lock()
    try:
        config = load_config()
        processed = load_processed()

        output_dir = BASE_DIR / config["output_dir"]
        summary_dir = BASE_DIR / config.get("summary_dir", "summaries")
        output_dir.mkdir(exist_ok=True)
        summary_dir.mkdir(exist_ok=True)

        costs_path = BASE_DIR / "costs.xlsx"
        openai_model = config.get("openai_model", "gpt-4o-mini")
        today = datetime.now().strftime("%Y-%m-%d")

        log.info("Fetching playlist...")
        videos = get_playlist_videos(config["playlist_url"])
        log.info("Found %d total videos in playlist.", len(videos))

        new_videos = [v for v in videos if v["id"] not in processed]
        if not new_videos:
            log.info("No new videos. Done.")
            return

        log.info("Processing %d new video(s)...", len(new_videos))
        total_cost = 0.0

        for i, video in enumerate(new_videos, 1):
            vid_id = video["id"]
            title = video["title"]
            safe_name = sanitize_filename(title)
            out_file = output_dir / f"{safe_name} [{vid_id}].txt"
            summary_file = summary_dir / f"{safe_name} [{vid_id}].md"

            log.info("[%d/%d] %s", i, len(new_videos), title)

            try:
                # Step 1: Transcribe
                success = False
                if config.get("prefer_captions", True):
                    log.info("  Trying captions...")
                    success = try_download_captions(vid_id, out_file, config.get("caption_lang", "en"))
                    if success:
                        log.info("  Saved captions to %s", out_file.name)

                if not success:
                    if not has_ffmpeg:
                        log.warning("  No captions and ffmpeg not available — skipping '%s'.", title)
                        continue
                    log.info("  No captions found, using Whisper...")
                    transcribe_with_whisper(vid_id, out_file, config.get("whisper_model", "base"))
                    log.info("  Saved transcription to %s", out_file.name)

                # Step 2: Summarize with OpenAI
                log.info("  Summarizing with %s...", openai_model)
                transcript_text = out_file.read_text(encoding="utf-8")
                summary, in_tokens, out_tokens = summarize_transcript(transcript_text, title, openai_model)
                summary_file.write_text(f"# {title}\n\n{summary}", encoding="utf-8")
                log.info("  Saved summary to %s", summary_file.name)

                # Step 3: Log cost
                cost = log_cost(costs_path, today, title, openai_model, in_tokens, out_tokens)
                total_cost += cost
                log.info("  Tokens: %d in / %d out — Cost: $%.6f", in_tokens, out_tokens, cost)

                processed.add(vid_id)
                save_processed(processed)

            except Exception:
                log.exception("  Failed to process '%s' — will retry next run.", title)

        log.info("Done. Processed %d video(s). Total cost today: $%.6f", len(new_videos), total_cost)

    finally:
        release_lock()


if __name__ == "__main__":
    main()
