"""Build an attributed, offline species fact catalog from public natural-history sources.

Run from the repository root. --refresh downloads the versioned BirdNET taxonomy;
otherwise the previously downloaded .cache/all-species-descriptions.json is used.
Wikipedia requests supplement records without a Wikipedia-sourced description.
No AI-authored source descriptions are accepted as facts.
"""
import argparse
import concurrent.futures
import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / '.cache'
OUTPUT = ROOT / 'frontend/src/lib/data/species-facts'
SOURCE_URL = 'https://birdnet.cornell.edu/taxonomy/api/species'
SOURCE_VERSION = 'v0.5-Nov2026'
USER_AGENT = 'BirdNETGoPlusFacts/1.0 (https://github.com/jumboman32/birdnet-go-plus/issues) python-urllib'
PAGE_SIZE = 500
WORKERS = 3
WIKI_BATCH_SIZE = 20
REQUEST_TIMEOUT = 45
WIKI_REQUEST_PAUSE = 1
RATE_LIMIT_BACKOFF = 60
MAX_FACTS = 3
MIN_WORDS = 8
MAX_WORDS = 55
LICENSE_URL = 'https://creativecommons.org/licenses/by-sa/4.0/'
INTERESTING = re.compile(r'\b(only|unique|unlike|unusual|remarkable|mimic\w*|imitat\w*|remember\w*|cach\w*|tool\w*|venom\w*|poison\w*|sleep\w*|hudd\w*|largest|smallest|fastest|longest|heaviest|lightest|thousand\w*|hundred\w*|ferment\w*|parasit\w*|courtship|display|danc\w*|cooperativ\w*|hibernat\w*|torpor|echolocat\w*|bioluminescen\w*|camouflag\w*)\b', re.I)
NATURAL_HISTORY = re.compile(r'\b(feed\w*|eat\w*|nest\w*|egg\w*|chick\w*|sing\w*|song\w*|call\w*|breed\w*|migrat\w*|hunt\w*|prey|forag\w*|surviv\w*|lifespan|weight|weigh\w*|wingspan|predator\w*|territor\w*|endemic|nocturnal|diurnal|dive\w*|diving|plumage|tail|wing\w*|rainforest|island\w*|habitat|found|colour\w*|color\w*)\b', re.I)
LOW_VALUE = re.compile(r'\b(species of|family|genus|described by|first described|binomial|synonym|taxonom\w*|subspecies|IUCN|least concern|endangered|conservation|etymolog\w*)\b', re.I)

def request_json(url):
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, 'Accept': 'application/json'})
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code != 429 or attempt == 2:
                raise
            retry_after = error.headers.get("Retry-After", "")
            delay = int(retry_after) if retry_after.isdigit() else RATE_LIMIT_BACKOFF
            print(f"Source rate limit; pausing {delay}s before retry", flush=True)
            time.sleep(delay)
        except (OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(attempt + 1)

def fetch_catalog():
    def page(number):
        params = {'per_page': PAGE_SIZE, 'locale': 'en', 'page': number,
                  'fields': 'scientific_name,scientific_name_aliases,common_name,taxon_group,record_type,descriptions,description_source,description_sources,wikipedia_urls'}
        return request_json(SOURCE_URL + '?' + urllib.parse.urlencode(params))
    first = page(1)
    if first['taxonomy_version'] != SOURCE_VERSION:
        raise ValueError('Review the source version and licensing before updating the catalog')
    rows = first['results'] if 'results' in first else first['data']
    count = (first['total'] + PAGE_SIZE - 1) // PAGE_SIZE
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for batch in pool.map(page, range(2, count + 1)):
            if batch['taxonomy_version'] != SOURCE_VERSION:
                raise ValueError('Taxonomy changed during download')
            rows.extend(batch.get('results', batch.get('data', [])))
    (CACHE / 'all-species-descriptions.json').write_text(json.dumps(rows, ensure_ascii=False), encoding='utf-8')
    return rows

def select_facts(text):
    # Keep complete source sentences; never join unrelated sentences or invent a claim.
    text = re.sub(r'\[[\d, –-]+\]', '', text)
    candidates = []
    seen = set()
    for index, raw in enumerate(re.split(r'(?<=[.!?])\s+(?=[A-Z0-9“"(])|\n+', text)):
        sentence = ' '.join(raw.split())
        words = sentence.split()
        if not MIN_WORDS <= len(words) <= MAX_WORDS or sentence[-1:] not in '.!?':
            continue
        if sentence.startswith(('==', 'See also', 'References', 'External links')) or '<' in sentence or sentence in seen:
            continue
        seen.add(sentence)
        score = len(INTERESTING.findall(sentence)) * 8 + len(NATURAL_HISTORY.findall(sentence)) * 2 - len(LOW_VALUE.findall(sentence)) * 5
        if score <= 0:
            continue
        candidates.append((score, index, sentence))
    candidates.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in candidates[:MAX_FACTS]]

def wiki_title(row):
    source = row.get('wikipedia_urls', {}).get('en', '')
    if source.startswith('https://en.wikipedia.org/wiki/'):
        return urllib.parse.unquote(source.split('/wiki/', 1)[1]).replace('_', ' ')
    return row['scientific_name']

def supplement_wikipedia(rows):
    cache_file = CACHE / 'species-fact-wikipedia.json'
    cached = json.loads(cache_file.read_text(encoding='utf-8')) if cache_file.exists() else {}
    cached = {key: value for key, value in cached.items() if value.get('text') or value.get('checked')}
    pending = [r for r in rows if r['scientific_name'] not in cached]
    batches = [pending[i:i + WIKI_BATCH_SIZE] for i in range(0, len(pending), WIKI_BATCH_SIZE)]
    def fetch(batch):
        time.sleep(WIKI_REQUEST_PAUSE)
        params = {'action': 'query', 'format': 'json', 'formatversion': '2', 'prop': 'extracts|info|pageprops',
                  'inprop': 'url', 'explaintext': '1', 'exintro': '1', 'exlimit': str(WIKI_BATCH_SIZE), 'redirects': '1',
                  'titles': '|'.join(dict.fromkeys(wiki_title(row) for row in batch))}
        result = request_json('https://en.wikipedia.org/w/api.php?' + urllib.parse.urlencode(params))
        if 'error' in result:
            raise ValueError('Wikipedia rejected a fact-source query')
        query = result.get('query', {})
        redirects = {x['from']: x['to'] for x in query.get('normalized', []) + query.get('redirects', [])}
        pages = {p['title']: p for p in query.get('pages', []) if 'missing' not in p and 'disambiguation' not in p.get('pageprops', {})}
        output = {}
        for row in batch:
            title = wiki_title(row)
            visited = set()
            while title in redirects and title not in visited:
                visited.add(title)
                title = redirects[title]
            page = pages.get(title, {})
            output[row['scientific_name']] = {'text': page.get('extract', ''), 'url': page.get('fullurl', ''), 'checked': True}
        return output
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for index, output in enumerate(pool.map(fetch, batches)):
            cached.update(output)
            temporary = cache_file.with_suffix('.tmp')
            temporary.write_text(json.dumps(cached, ensure_ascii=False), encoding='utf-8')
            temporary.replace(cache_file)
            if index % 10 == 0:
                print(f'Wikipedia batches: {index + 1}/{len(batches)}', flush=True)
    return cached

def build(rows, curated, wiki):
    shards = {chr(i): {} for i in range(ord('a'), ord('z') + 1)}
    missing = []
    count = 0
    total_facts = 0
    for row in rows:
        name = row['scientific_name']
        facts = list(curated.get(name, []))[:MAX_FACTS]
        provenance = row.get('description_sources', {}).get('en', row.get('description_source'))
        text = row.get('descriptions', {}).get('en', '') if provenance == 'wikipedia' else ''
        source_url = row.get('wikipedia_urls', {}).get('en', '')
        supplement = wiki.get(name, {})
        if supplement.get('text'):
            text, source_url = supplement['text'], supplement['url']
        if source_url.startswith('https://en.wikipedia.org/wiki/'):
            for sentence in select_facts(text):
                if len(facts) >= MAX_FACTS:
                    break
                facts.append({'text': sentence, 'sourceName': 'Wikipedia', 'sourceUrl': source_url,
                              'licenseUrl': LICENSE_URL, 'excerpt': True})
        if not facts:
            missing.append({'scientificName': name, 'commonName': row.get('common_name', '')})
        else:
            count += 1
        total_facts += len(facts)
        entry = {'scientificName': name, 'facts': facts}
        for alias in [name] + row.get('scientific_name_aliases', []):
            key = alias.strip().lower()
            if key and key[0] in shards:
                # A canonical name wins over an old synonym shared by multiple taxa.
                if key not in shards[key[0]] or alias == name:
                    shards[key[0]][key] = entry
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for letter, entries in shards.items():
        (OUTPUT / f'{letter}.json').write_text(json.dumps(entries, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    manifest = {'taxonomyVersion': SOURCE_VERSION, 'sourceUrl': 'https://birdnet.cornell.edu/taxonomy/download',
                'sourceLicense': LICENSE_URL, 'sourceSHA256': hashlib.sha256((CACHE / 'all-species-descriptions.json').read_bytes()).hexdigest(),
                'species': len(rows), 'speciesWithFacts': count, 'facts': total_facts, 'missing': missing}
    (OUTPUT / 'coverage.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: manifest[key] for key in ['species', 'speciesWithFacts', 'facts']}), flush=True)
    return manifest

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--refresh', action='store_true')
    args = parser.parse_args()
    CACHE.mkdir(exist_ok=True)
    rows = fetch_catalog() if args.refresh else json.loads((CACHE / 'all-species-descriptions.json').read_text(encoding='utf-8'))
    rows = [row for row in rows if row.get('record_type') == 'species']
    curated = json.loads((ROOT / 'frontend/src/lib/data/species-facts-curated.json').read_text(encoding='utf-8'))
    needed = [r for r in rows if not select_facts(r.get('descriptions', {}).get('en', '')) or r.get('description_sources', {}).get('en', r.get('description_source')) != 'wikipedia']
    wiki = supplement_wikipedia(needed)
    build(rows, curated, wiki)

if __name__ == '__main__':
    main()
