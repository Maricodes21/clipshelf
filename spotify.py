"""Resolve a Spotify track to reviewable YouTube candidates."""
from html.parser import HTMLParser
import json
import re
import subprocess
import unicodedata
from urllib.request import Request, urlopen


class TrackMetadata(HTMLParser):
    def __init__(self):
        super().__init__()
        self.fields = {}
        self.artists = []

    def handle_starttag(self, tag, attributes):
        if tag != 'meta':
            return
        attrs = dict(attributes)
        key = attrs.get('property') or attrs.get('name')
        value = attrs.get('content')
        if not value:
            return
        if key == 'music:musician_description':
            if value not in self.artists:
                self.artists.append(value)
        elif key in ('og:title', 'og:description', 'og:image', 'music:duration'):
            self.fields.setdefault(key, value)


def read_track(url):
    parser = TrackMetadata()
    try:
        with urlopen(Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=15) as response:
            parser.feed(response.read(512_000).decode('utf-8', errors='replace'))
    except OSError as exc:
        raise ValueError('Could not read this Spotify track. Check that the track is available and try again.') from exc
    fields = parser.fields
    title = fields.get('og:title', '').strip()
    artist = ', '.join(parser.artists) or fields.get('og:description', '').partition(' · ')[0].strip()
    if not title or title == 'Spotify' or not artist:
        raise ValueError('Spotify did not return a song title and artist for this link.')
    duration = fields.get('music:duration', '')
    return dict(title=title, creator=artist, duration=int(duration) if duration.isascii() and duration.isdigit() and len(duration) < 8 else None, thumbnail=fields.get('og:image'))


def words(value):
    normalized = unicodedata.normalize('NFKD', value.casefold())
    return ' '.join(re.findall(r'[^\W_]+', ''.join(c for c in normalized if not unicodedata.combining(c))))


def rank_matches(track, entries):
    title = words(track['title'])
    artist = words(track['creator'].split(', ')[0])
    ranked = []
    seen = set()
    alternate = re.compile(r'\b(?:cover|karaoke|live|remix|sped up|slowed|instrumental|reaction|tutorial|nightcore|mashup|acoustic|remaster(?:ed)?)\b')
    original = set(alternate.findall(title))
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        video_id = entry.get('id') or ''
        name = entry.get('title') or ''
        channel = entry.get('channel') or entry.get('uploader') or ''
        duration = entry.get('duration')
        name_words = words(name)
        if not re.fullmatch(r'[\w-]{11}', video_id, re.ASCII) or video_id in seen or not duration:
            continue
        if not title or not artist or f' {title} ' not in f' {name_words} ':
            continue
        if f' {artist} ' not in f' {name_words} {words(channel)} ':
            continue
        channel_words = words(channel)
        if entry.get('live_status') in ('is_live', 'is_upcoming') or set(alternate.findall(name_words)) - original:
            continue
        difference = abs(duration - track['duration']) if track['duration'] else 0
        if track['duration'] and difference > max(20, track['duration'] * .12):
            continue
        seen.add(video_id)
        # Prefer studio uploads from the artist's Topic channel and versions closest in length.
        score = (30 if channel_words == f'{artist} topic' else 0) + (12 if channel_words == artist else 0)
        score += 10 if name_words == title else 0
        score += 8 if 'official audio' in name_words else 0
        ranked.append((score - difference, dict(title=name, creator=channel, duration=duration,
                                               url=f'https://www.youtube.com/watch?v={video_id}')))
    ranked.sort(key=lambda item: item[0], reverse=True)
    return [entry for _, entry in ranked[:5]]


def find_matches(track, command, creationflags):
    query = f"{track['creator']} {track['title']} official audio"[:400]
    try:
        result = subprocess.run(command + ['--flat-playlist', '--dump-single-json', '--', f'ytsearch15:{query}'],
                                capture_output=True, encoding='utf-8', errors='replace', timeout=45,
                                creationflags=creationflags)
        if result.returncode:
            raise ValueError('YouTube search is unavailable right now. Try checking the track again.')
        return rank_matches(track, json.loads(result.stdout).get('entries') or [])
    except subprocess.TimeoutExpired as exc:
        raise ValueError('YouTube search took too long. Try checking the track again.') from exc
    except json.JSONDecodeError as exc:
        raise ValueError('YouTube search returned an unreadable response. Try again.') from exc
