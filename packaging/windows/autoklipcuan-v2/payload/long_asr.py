"""Bounded local ASR jobs with absolute timestamps and one remote audio download."""
import html
import math
import sys
import tempfile
from pathlib import Path

import asr_engine as asr
import clip_analysis as ca

MAX_LOCAL = 7200
CHUNK_SECONDS = 300
SILENCE = 'Tidak ada dialog terdeteksi dalam rentang terpilih'


def plan_ranges(start, end, duration, language, remote=False):
    if not all(type(x) in (int, float) and math.isfinite(x) for x in (start, end, duration)):
        raise ValueError('Rentang ASR invalid')
    if language not in asr.LANGUAGES:
        raise ValueError('Bahasa ASR invalid')
    if not 0 <= start < end <= duration or not 1 <= end-start <= MAX_LOCAL:
        raise ValueError('Rentang transkripsi panjang harus 1–7200 detik dalam durasi video')
    if remote and duration > asr.MAX_REMOTE:
        raise ValueError('Smart Link ASR maksimum 30 menit sumber. Gunakan Full Download untuk video lebih panjang.')
    a, b = round(start*1000), min(round(end*1000), math.floor(duration*1000))
    if b-a < 1000:
        raise ValueError('Rentang audio kurang dari satu detik')
    # Equal segments avoid a subsecond final fragment and accumulate no drift.
    n = math.ceil((b-a)/(CHUNK_SECONDS*1000))
    edges = [a+(b-a)*i//n for i in range(n+1)]
    return list(zip(edges, edges[1:]))


def validated_cues(result, a, b):
    if result.get('start_ms') != a or result.get('end_ms') != b:
        raise ValueError('Rentang hasil ASR tidak cocok')
    rows = ca.parse_subtitles(result['transcript'], b)
    if len(rows) != result['segment_count'] or any(not a <= r['start_ms'] < r['end_ms'] <= b for r in rows):
        raise ValueError('Cue hasil ASR tidak cocok dengan rentang')
    return rows


def render_vtt(rows):
    parts = ['WEBVTT', '']
    for i, r in enumerate(rows, 1):
        parts.extend([str(i), asr.timestamp(r['start_ms'])+' --> '+asr.timestamp(r['end_ms']),
                      html.escape(r['text']), ''])
    value = '\n'.join(parts)
    if len(value) > ca.MAX_SUB or len(value.encode('utf-8')) > ca.MAX_SUB:
        raise ValueError('Transkrip melebihi batas penyimpanan; pilih rentang lebih pendek')
    return value


def transcribe_long(root, path, duration, ranges, language, remote, cancelled, notify):
    """ASR is entirely local. Cancel is cooperative at download/chunk boundaries."""
    cues = []
    languages = set()
    silent = 0
    with tempfile.TemporaryDirectory(prefix='klip-long-asr-') as folder:
        if cancelled():
            return None
        if remote:
            notify(phase='downloading')
            folder = Path(folder)
            asr.run([sys.executable, '-m', 'yt_dlp', '--ignore-config', '--no-playlist',
                     '--no-progress', '--no-part', '--max-filesize', str(asr.MAX_AUDIO_BYTES),
                     '-f', 'ba', '-o', str(folder/'audio.%(ext)s'), '--', path], 300)
            files = [p for p in folder.glob('audio.*') if p.is_file()]
            if len(files) != 1 or not 0 < files[0].stat().st_size <= asr.MAX_AUDIO_BYTES:
                raise ValueError('Audio Smart Link tidak tersedia atau terlalu besar')
            path = str(files[0])
        for i, (a, b) in enumerate(ranges, 1):
            if cancelled():
                return None
            notify(phase='transcribing', current=i)
            try:
                result = asr.transcribe(root, path, duration, a/1000, b/1000, language, False)
            except ValueError as exc:
                if str(exc) != SILENCE:
                    raise
                silent += 1
            else:
                cues.extend(validated_cues(result, a, b))
                languages.add(result['language'])
                # Bound memory before subsequent batches.
                render_vtt(cues)
            notify(processed=i, segment_count=len(cues), silent_chunks=silent,
                   processed_seconds=(b-ranges[0][0])/1000)
        if cancelled():
            return None
    if not cues:
        raise ValueError(SILENCE)
    vtt = render_vtt(cues)
    if len(ca.parse_subtitles(vtt, ranges[-1][1])) != len(cues):
        raise ValueError('Validasi akhir transkrip gagal')
    return dict(transcript=vtt, segment_count=len(cues), languages=sorted(languages),
                start_ms=ranges[0][0], end_ms=ranges[-1][1],
                silent_chunks=silent, remote_audio_only=remote, mode='transcript_only',
                render_started=False)
