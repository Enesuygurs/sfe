"""Yeni sürüm denetimi: GitHub'daki son sürümün numarasına bakar. Kullanıcıyla ilgili hiçbir bilgi gönderilmez."""
import re

import requests

LATEST = 'https://api.github.com/repos/Enesuygurs/sfe/releases/latest'


def version_tuple(text):
    return tuple(int(n) for n in re.findall(r'\d+', text)[:3])


def newer_release(current, url=LATEST):
    """Daha yeni sürüm varsa (numara, sayfa adresi), yoksa None."""
    response = requests.get(url, timeout=8, headers={'Accept': 'application/vnd.github+json'})
    response.raise_for_status()
    data = response.json()
    tag, page = data.get('tag_name', ''), data.get('html_url', '')
    if version_tuple(tag) > version_tuple(current) and page.startswith('https://github.com/Enesuygurs/sfe/'):
        return tag.lstrip('v'), page
    return None
