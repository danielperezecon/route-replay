"""Guided experiments using only the bundled fictional fixtures."""
import json
from pathlib import Path

from . import evaluation, history
from .snapshot_io import Invalid, require


EXAMPLES = Path(__file__).resolve().with_name('examples')
# The wheel places the source tree's public examples inside the package.
if not EXAMPLES.is_dir() and (EXAMPLES.parent.parent / 'pyproject.toml').is_file():
    EXAMPLES = EXAMPLES.parent.parent / 'examples'

TEMPLATES = ('hubspot', 'salesforce', 'custom', 'history')
HISTORY = ('hubspot.json', 'hub-map.json', 'hs-decisions.csv', 'hs-market.csv', 'hs-size.csv',
           'current.json', 'candidate.json', 'visits.json', 'capture-map.json', 'visits.csv',
           'evaluation.json', 'protections.json', 'actions.csv', 'reviews.csv')


def _files(template):
    if template == 'history':
        return {name: (EXAMPLES / 'history' / name).read_bytes() for name in HISTORY}
    source = 'localized' if template == 'custom' else template
    names = ['current.json', 'proposed.json', 'checks.json', f'{source}.json', f'{source}.csv',
             f'{source}-map.json']
    if template == 'hubspot':
        names.extend(['evaluation.json', 'observed.csv', 'expected.csv'])
    files = {name: (EXAMPLES / name).read_bytes() for name in names}
    if template == 'custom':
        run = json.loads(files.pop('localized.json'))
        mapping = json.loads(files.pop('localized-map.json'))
        run.update(data='custom.csv', mapping='custom-map.json')
        mapping['source'] = 'generic.snapshot'
        files['custom.csv'] = files.pop('localized.csv')
        files['custom.json'] = (json.dumps(run, indent=2) + '\n').encode()
        files['custom-map.json'] = (json.dumps(mapping, indent=2, ensure_ascii=False) + '\n').encode()
    return files


def initialize(directory, template, prog):
    files = _files(template)
    try:
        directory.mkdir(mode=0o700)
    except FileExistsError:
        raise Invalid('destination already exists; choose a new directory') from None
    for name, content in files.items():
        with (directory / name).open('xb') as output:
            output.write(content)
    # Keep user paths private while letting the shell expand the same quoted path as init.
    print('Created a fictional experiment. Stay in this directory and the same shell.')
    print('Make sure the trial variable names the folder you just gave init.')
    if template == 'history':
        print('Audit and replay intentionally exit 3. Run each line separately:')
        print(f'  {prog} history audit "$trial/hubspot.json"')
        print(f'  {prog} history replay "$trial/hubspot.json" --cases 5 --explain 1')
        print(f'  {prog} history evaluate "$trial/evaluation.json" --explain 2')
    elif template == 'hubspot':
        print(f'  {prog} snapshot inspect "$trial/hubspot.csv"')
        print(f'  {prog} snapshot compare "$trial/hubspot.json" --cases 5')
        print(f'  {prog} snapshot evaluate "$trial/evaluation.json" --explain 4')
    else:
        print(f'  {prog} snapshot check "$trial/{template}.json" --cases 5')
    if template != 'history':
        print('Edit "$trial/proposed.json" for a different cutoff. Keep "$trial/current.json" fixed.')


def _ratio(score):
    return f"{score['count']}/{score['total']}"


def demo(example, prog):
    if example == 'history':
        folder = EXAMPLES / 'history'
        proxy, status = history.compare(folder / 'hubspot.json')
        capture, result = history.evaluate(folder / 'evaluation.json')
        require((status, result) == (3, 0), 'historical example did not reproduce the expected decisions')
        print('Fictional history | Enterprise cutoff: 250 to 200 employees, Portugal first.')
        print(f"CRM estimate: {proxy['events']} attempts on {proxy['unique_entities']} records. "
              f"{proxy['changed']} moved, {proxy['unchanged']} unchanged, {proxy['indeterminate']} unresolved.")
        print('Attempt 1 moves from SMB to Enterprise. Two attempts lack a clear size.')
        print(f"{proxy['status']} (exit {status}): missing earlier size and conflicting updates.")
        print('CRM update time does not prove when a router read the value.')
        print(f"Separate captured attempts: {_ratio(capture['baseline_correctness'])} to "
              f"{_ratio(capture['candidate_correctness'])} correct against reviews.")
        print(f"{capture['status']}: {capture['outcomes']['corrected']} fixed, "
              f"{capture['outcomes']['regressed']} new mistakes. Not rollout approval.")
        print('Explore in this same shell:')
        print('  trial="Historical trial"')
        print(f'  {prog} init "$trial" --template history')
        return

    plan = EXAMPLES / 'evaluation.json'
    proposal, status = evaluation.evaluate(plan, override=EXAMPLES / 'lower.json', explain=3)
    higher, higher_status = evaluation.evaluate(plan, override=EXAMPLES / 'higher.json', explain=4)
    alternative, result = evaluation.evaluate(plan)
    detail = proposal['explain']
    require(status == 1 and proposal['violations'] == ['max_new_regressions'] and
            detail['business_outcome'] == 'regressed' and higher_status == 0 and
            higher['explain']['business_outcome'] == 'still_incorrect' and
            proposal['candidate_correctness'] == higher['candidate_correctness'] and result == 0,
            'snapshot example did not reproduce the expected regression')
    print('Same accuracy, different risk. Which Enterprise cutoff would you ship?')
    print(f"Fictional baseline: {_ratio(proposal['baseline_agreement'])} logged actions matched, "
          f"{_ratio(proposal['baseline_correctness'])} correct against reviews.")
    print('Keep Portugal local. Lower the cutoff from 250 employees:')
    print(f"199: {_ratio(proposal['candidate_correctness'])} correct. {proposal['status']}. "
          f"{proposal['changed']} moves, {proposal['outcomes']['corrected']} fixes (records 4 and 5).")
    print(f"  New mistake: record {detail['record']} moves from {detail['baseline'][1]} to "
          f"{detail['candidate'][1]}.")
    print(f"  Review calls for {detail['expected']}. Volume and territory checks pass.")
    print(f"201: {_ratio(higher['candidate_correctness'])} correct. {higher['status']}. "
          f"{higher['outcomes']['regressed']} new mistakes.")
    print('  This fixes record 5 but keeps record 4 in SMB instead of Enterprise.')
    print('  The rule forbids new regressions, not an existing mistake.')
    print(f"200: {_ratio(alternative['candidate_correctness'])} correct. {alternative['status']}. "
          'Both misses fixed.')
    print(f'The 199 evaluation exits {status} for the new error. This guided demo exits 0')
    print('because it reproduced the expected rejection. These results cover this snapshot only.')
    print('Try your own cutoff in this same shell:')
    print('  trial="Routing trial"')
    print(f'  {prog} init "$trial"')
    print('For historical evidence:')
    print(f'  {prog} demo history')
