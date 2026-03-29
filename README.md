# YouTube Notes Taker

Automated pipeline that monitors a YouTube playlist, transcribes new videos, and generates structured AI-powered summaries — all on a daily schedule.

![Python](https://img.shields.io/badge/Python-3.10+-blue)
![License](https://img.shields.io/badge/License-MIT-green)

## What It Does

```
YouTube Playlist → Transcription → AI Summary → Organized Notes
```

1. **Monitors** your YouTube playlist for newly added videos
2. **Transcribes** each video using YouTube captions (or Whisper locally as fallback)
3. **Summarizes** transcripts with OpenAI into structured notes with key takeaways, detailed notes, and action items
4. **Tracks costs** per video in an Excel spreadsheet
5. **Runs daily** via Windows Task Scheduler (or cron on Linux/Mac)

## Output

```
transcripts/          Raw transcript text files
summaries/            Structured markdown summaries
costs.xlsx            API cost tracking (per-video, per-day)
```

### Sample Summary Structure

```markdown
## Key Takeaways
- 3-5 most important lessons

## Detailed Notes
- Broken into logical sections with examples and data

## Action Items
- Concrete, specific steps to apply immediately

## One-Line Summary
- Core message in one sentence
```

## Setup

### Prerequisites

- Python 3.10+
- [ffmpeg](https://ffmpeg.org/download.html) (required only for Whisper fallback)
- [OpenAI API key](https://platform.openai.com/api-keys)

### Installation

```bash
git clone https://github.com/YOUR_USERNAME/youtube-notes-taker.git
cd youtube-notes-taker
pip install -r requirements.txt
```

### Configuration

1. **Set your API key** — copy `.env.example` to `.env` and add your OpenAI key:

```bash
cp .env.example .env
# Edit .env and paste your key
```

2. **Set your playlist** — edit `config.json`:

```json
{
    "playlist_url": "https://www.youtube.com/playlist?list=YOUR_PLAYLIST_ID",
    "output_dir": "transcripts",
    "summary_dir": "summaries",
    "whisper_model": "base",
    "prefer_captions": true,
    "caption_lang": "en",
    "openai_model": "gpt-4o-mini"
}
```

| Option | Description |
|--------|-------------|
| `playlist_url` | Your YouTube playlist URL |
| `output_dir` | Where raw transcripts are saved |
| `summary_dir` | Where AI summaries are saved |
| `whisper_model` | Whisper model size: `tiny`, `base`, `small`, `medium`, `large` |
| `prefer_captions` | Try YouTube captions first before Whisper (`true` recommended) |
| `caption_lang` | Preferred caption language |
| `openai_model` | Model for summarization (`gpt-4o-mini` is cheapest) |

## Usage

### Run Manually

```bash
python main.py
```

### Schedule Daily (Windows)

Run in PowerShell as Administrator:

```powershell
$action = New-ScheduledTaskAction -Execute "C:\path\to\youtube-notes-taker\run.bat"
$trigger = New-ScheduledTaskTrigger -Daily -At 10:00AM
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopOnIdleEnd
Register-ScheduledTask -TaskName "YouTubeNotesTaker" -Action $action -Trigger $trigger -Settings $settings
```

### Schedule Daily (Linux/Mac)

```bash
crontab -e
# Add: 0 10 * * * cd /path/to/youtube-notes-taker && python main.py
```

## How It Works

```
┌─────────────────┐     ┌──────────────────┐     ┌─────────────────┐
│  YouTube        │     │  Transcription   │     │  Summarization  │
│  Playlist       │────>│                  │────>│                 │
│  (yt-dlp)       │     │  Captions first  │     │  OpenAI API     │
│                 │     │  Whisper fallback │     │  (gpt-4o-mini)  │
└─────────────────┘     └──────────────────┘     └─────────────────┘
                                                         │
                              ┌───────────────────────────┤
                              │                           │
                        ┌─────▼──────┐             ┌──────▼──────┐
                        │ summaries/ │             │ costs.xlsx  │
                        │ (.md)      │             │ (tracking)  │
                        └────────────┘             └─────────────┘
```

- **No YouTube API key needed** — uses yt-dlp for all YouTube interactions
- **Whisper runs locally** — no transcription API costs
- **Idempotent** — tracks processed videos in `processed.json`, safe to re-run
- **Fault tolerant** — failed videos are retried on next run

## Cost

Using `gpt-4o-mini` (default), summarization costs ~$0.001 per video. A playlist of 100 videos costs roughly $0.10.

## License

MIT
