"""Publish the indexes needed for browsing separately from the selected detail."""
from collections import defaultdict
import hashlib
import json
from pathlib import Path

from update_model_evals import DATA_PATTERN


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def fields(record, names):
    return {name: record[name] for name in names.split() if name in record}


def write_detail(directory, key, value):
    # IDs can contain punctuation. Keep paths safe and stable across daily builds.
    name = hashlib.sha256(key.encode()).hexdigest()[:20] + '.json'
    content = encode(value).encode()
    (directory / name).write_bytes(content)
    version = hashlib.sha256(content).hexdigest()[:12]
    return f'./{directory.name}/{name}?v={version}'


def write_trends_view(output: Path):
    data = json.loads((output / 'data/trends_topics.json').read_text())
    directory = output / 'trends/details'
    directory.mkdir()
    for topic in data['topics']:
        adoption = [{'name': item['name'], 'reports': [fields(report, 'provider url sourceUrl')
                                                      for report in item['reports']]}
                    for item in topic.pop('trackedUse')[:3]]
        details = {'trackedUse': adoption, 'windows': {}}
        for period, window in topic['windows'].items():
            repos = window.pop('repos')
            details['windows'][period] = {
                'releases': [fields(row, 'name date description url dateBasis') for row in window.pop('releases')],
                'repos': [fields(repo, 'name url names stars') for repo in repos if repo['stars'] > 0],
            }
            window['previousStars'] = sum(repo['previous'] for repo in repos)
        topic['detailUrl'] = write_detail(directory, topic['id'], details)
    page = output / 'trends/index.html'
    tag = '<script id="trends-summary" type="application/json">' + encode(data).replace('<', r'\u003c') + '</script>'
    marker = '<script src="./trends.js"'
    html = page.read_text()
    assert marker in html
    page.write_text(html.replace(marker, tag + marker, 1))


def write_model_view(output: Path):
    page = output / 'model-evals/index.html'
    html = page.read_text()
    match = DATA_PATTERN.search(html)
    if not match:
        raise ValueError('Missing embedded Model Evals dataset')
    data = json.loads(match[2])
    directory = page.parent / 'details'
    directory.mkdir()
    matrix = fields(data, 'navigation flagship_models company_trends')
    matrix['manifest'] = fields(data['manifest'], 'batchReview')
    # Matrix navigation only exposes models with at least one numeric score.
    observed_models = {row['model_id'] for row in data['observations']}
    matrix['models'] = {key: fields(data['models'][key], 'id name organization source date model_card_url')
                        for key in sorted(observed_models)}
    matrix['scoredModels'] = sorted({row['model_id'] for row in data['observations']
                                     if row.get('scale_verified') is True
                                     and isinstance(row.get('display_value'), (int, float))})
    companies = defaultdict(lambda: {'observations': [], 'benchmarks': {}, 'headlines': {}})
    benchmark_companies = defaultdict(set)
    for row in data['observations']:
        company = data['models'][row['model_id']]['organization']
        companies[company]['observations'].append(fields(
            row, 'model_id benchmark_id scale_verified display_value display_text value raw_value coverage_only setting kind'))
        benchmark_companies[row['benchmark_id']].add(company)
    for key, benchmark in data['benchmarks'].items():
        detail = {'benchmarks': {key: benchmark}}
        for name in ('charts', 'report_audits', 'benchmark_audits'):
            detail[name] = {key: data[name][key]} if key in data.get(name, {}) else {}
        for name in ('model_benchmark_audits', 'report_comparisons'):
            if name in data:
                detail[name] = {model: {key: rows[key]} for model, rows in data[name].items() if key in rows}
        audits = [entry[key] for entry in detail.get('model_benchmark_audits', {}).values()]
        audits += list(detail['benchmark_audits'].values())
        snapshot_ids = {audit.get('snapshotId') or key for audit in audits if audit.get('coreEligible')}
        detail['leaderboard_snapshots'] = {sid: data['leaderboard_snapshots'][sid] for sid in sorted(snapshot_ids)
                                           if sid in data.get('leaderboard_snapshots', {})}
        for model, comparisons in detail.get('report_comparisons', {}).items():
            own = next(row for row in comparisons[key]['rows'] if row.get('model_id') == model)
            company = data['models'][model]['organization']
            companies[company]['headlines'].setdefault(model, {})[key] = fields(own, 'display_text raw_value value setting')
        summary = fields(benchmark, 'name capabilities domains categories scale_label')
        summary['detailUrl'] = write_detail(directory, key, detail)
        for company in benchmark_companies[key]:
            companies[company]['benchmarks'][key] = summary
    matrix.update(companies['OpenAI'])
    del companies['OpenAI']
    labs = page.parent / 'labs'
    labs.mkdir()
    matrix['companyUrls'] = {company: write_detail(labs, company, view)
                             for company, view in companies.items()}
    page.write_text(html[:match.start(2)] + encode(matrix).replace('<', r'\u003c') + html[match.end(2):])
