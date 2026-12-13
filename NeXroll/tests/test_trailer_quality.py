"""NeX-Up's 4K and Best quality settings must actually download 4K (issue #59).

Two things kept every trailer at 1080p. The settings page stores 4K as '2160',
which the downloader didn't know, so it fell back to the 1080p format. And even
with '4k', the format string asked for H.264 first, which YouTube only serves up
to 1080p, so the 1080p H.264 stream always won over the 2160p VP9/AV1 one.

These run yt-dlp's own format selector on a format list shaped like YouTube's,
so they need no network.
"""

import unittest
from unittest import mock

import yt_dlp

from backend.radarr_connector import (
    QUALITY_FORMATS,
    TrailerDownloader,
    normalize_quality,
)


def _video(format_id, vcodec, height, hdr=False, tbr=None):
    width = {360: 640, 480: 854, 720: 1280, 1080: 1920, 1440: 2560, 2160: 3840}[height]
    return {
        'format_id': format_id, 'url': f'https://example.invalid/{format_id}',
        'ext': 'mp4' if vcodec.startswith(('avc1', 'av01')) else 'webm',
        'vcodec': vcodec, 'acodec': 'none', 'width': width, 'height': height,
        'fps': 24, 'dynamic_range': 'HDR10' if hdr else 'SDR',
        'tbr': tbr or height * 3, 'protocol': 'https',
    }


def _audio(format_id, acodec, abr):
    return {
        'format_id': format_id, 'url': f'https://example.invalid/{format_id}',
        'ext': 'm4a' if acodec.startswith('mp4a') else 'webm',
        'vcodec': 'none', 'acodec': acodec, 'abr': abr, 'tbr': abr, 'protocol': 'https',
    }


def youtube_like_formats(max_height=2160, hdr=True):
    formats = [_audio('140', 'mp4a.40.2', 129), _audio('251', 'opus', 140)]
    for height, avc, vp9, av1 in [(360, '134', '243', '396'), (480, '135', '244', '397'),
                                  (720, '136', '247', '398'), (1080, '137', '248', '399'),
                                  (1440, None, '271', '400'), (2160, None, '313', '401')]:
        if height > max_height:
            continue
        if avc:  # YouTube has no H.264 above 1080p
            formats.append(_video(avc, 'avc1.640028', height))
        formats.append(_video(vp9, 'vp09.00.51.08', height))
        formats.append(_video(av1, 'av01.0.12M.08', height))
        if hdr and height >= 1080:
            formats.append(_video(f'{vp9}hdr', 'vp09.02.51.10.01.09.16.09.00', height, hdr=True))
    return formats


def pick(quality, formats):
    info = {'id': 'x', 'title': 'x', 'extractor': 'youtube', 'extractor_key': 'Youtube',
            'webpage_url': 'https://www.youtube.com/watch?v=x', 'formats': formats}
    with yt_dlp.YoutubeDL({'quiet': True, 'format': QUALITY_FORMATS[normalize_quality(quality)],
                           'merge_output_format': 'mp4'}) as ydl:
        result = ydl.process_ie_result(info, download=False)
    chosen = result.get('requested_formats') or [result]
    video = next(f for f in chosen if f.get('vcodec') != 'none')
    audio = next((f for f in chosen if f.get('acodec') != 'none'), None)
    return video, audio


class QualitySettingTests(unittest.TestCase):
    def test_settings_page_values_map_to_formats(self):
        # The settings page saves '720', '1080', '2160' and 'best'.
        self.assertEqual(normalize_quality('2160'), '4k')
        self.assertEqual(normalize_quality('4K'), '4k')
        self.assertEqual(normalize_quality('best'), 'best')
        self.assertEqual(normalize_quality('1080p'), '1080')
        self.assertEqual(normalize_quality('720'), '720')
        self.assertEqual(normalize_quality(None), '1080')
        self.assertEqual(normalize_quality('nonsense'), '1080')

    def test_downloader_uses_4k_format_for_2160(self):
        with mock.patch('pathlib.Path.mkdir'):
            downloader = TrailerDownloader('unused', '2160')
        self.assertEqual(downloader.get_format_string(), QUALITY_FORMATS['4k'])


class FormatSelectionTests(unittest.TestCase):
    def test_4k_and_best_pick_2160p(self):
        for quality in ('2160', '4k', 'best'):
            video, audio = pick(quality, youtube_like_formats())
            self.assertEqual(video['height'], 2160, quality)
            # SDR VP9 rather than AV1 or HDR: plays on more Plex clients.
            self.assertTrue(video['vcodec'].startswith('vp09.00'), video['vcodec'])
            self.assertEqual(video['dynamic_range'], 'SDR')
            self.assertTrue(audio['acodec'].startswith('mp4a'))

    def test_4k_falls_back_to_1440p_then_1080p_h264(self):
        video, _ = pick('2160', youtube_like_formats(max_height=1440))
        self.assertEqual(video['height'], 1440)
        video, _ = pick('2160', youtube_like_formats(max_height=1080))
        self.assertEqual(video['height'], 1080)
        self.assertTrue(video['vcodec'].startswith('avc1'))

    def test_4k_takes_av1_when_it_is_the_only_4k(self):
        formats = [f for f in youtube_like_formats(hdr=False)
                   if not (f.get('height') == 2160 and f['vcodec'].startswith('vp09'))]
        formats = [f for f in formats if f.get('height') != 1440]
        video, _ = pick('2160', formats)
        self.assertEqual(video['height'], 2160)
        self.assertTrue(video['vcodec'].startswith('av01'))

    def test_1080_and_720_still_prefer_h264(self):
        video, audio = pick('1080', youtube_like_formats())
        self.assertEqual((video['height'], video['vcodec'][:4]), (1080, 'avc1'))
        self.assertTrue(audio['acodec'].startswith('mp4a'))
        video, _ = pick('720', youtube_like_formats())
        self.assertEqual((video['height'], video['vcodec'][:4]), (720, 'avc1'))


if __name__ == '__main__':
    unittest.main()
