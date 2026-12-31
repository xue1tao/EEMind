"""Protocol regression tests use the real CLI and fixture answers, never a second model."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from validation import agent, verify


class AgentValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        kit = verify.frozen_review(cls.root / 'baseline')
        cls.enterClassContext(patch.object(agent, 'ROOT', kit))
        cls.refs = verify.reference(cls.root / 'trusted')
        cls.sample = agent.HERE / 'codex/evidence.zip'
        cls.files = verify.read_zip(cls.sample)

    def test_codex_replays(self):
        report = verify.evaluate(self.files, self.refs)
        self.assertEqual((report['cli_replayed'], report['answers_matching']), (5, 5))
        self.assertEqual(sum(t['files'] for t in report['tasks'].values()), 18)
        self.assertFalse(report['identity_verified'])
        public = verify.parse((agent.HERE / 'codex/score.json').read_bytes())
        self.assertEqual(public.pop('archive_sha256'), agent.digest(self.sample.read_bytes()))
        self.assertEqual(report, public)

    def test_round_01_replay_and_report(self):
        folder = agent.HERE / 'round-01'
        archive = folder / 'evidence.zip'
        files = verify.read_zip(archive)
        result = verify.evaluate(files, self.refs)
        result['archive_sha256'] = agent.digest(archive.read_bytes())
        self.assertEqual(result, verify.parse((folder / 'score.json').read_bytes()))
        self.assertEqual((result['cli_replayed'], result['answers_matching']), (5, 5))
        self.assertFalse(result['identity_verified'])
        self.assertEqual(result['model'], '待核实')
        report = (agent.HERE / 'REPORT.md').read_text(encoding='utf8')
        self.assertIn(result['archive_sha256'], report)
        outputs = {n.split('/')[2] for n in files if '/out/' in n}
        self.assertEqual(len(outputs), 5)
        self.assertTrue(all(name in report for name in outputs))
        self.assertTrue(outputs.isdisjoint(n.split('/')[2] for n in self.files if '/out/' in n))
        for task in agent.TASKS:
            key = task + '/command.json'
            self.assertNotEqual(verify.parse(files[key])['started'], verify.parse(self.files[key])['started'])

    def test_round_02_keeps_conflicting_self_report(self):
        folder = agent.HERE / 'round-02'
        archive = folder / 'evidence.zip'
        result = verify.evaluate(verify.read_zip(archive), self.refs)
        result['archive_sha256'] = agent.digest(archive.read_bytes())
        self.assertEqual(result, verify.parse((folder / 'score.json').read_bytes()))
        self.assertEqual((result['provider'], result['model']), ('Anthropic', 'Sonnet 5'))
        self.assertEqual((result['cli_replayed'], result['answers_matching']), (5, 5))
        self.assertFalse(result['identity_verified'])
        report = (agent.HERE / 'REPORT.md').read_text(encoding='utf8')
        self.assertIn(result['archive_sha256'], report)
        self.assertIn('deepseek-flash', report)

    def test_checkout_replays_all_archived_records(self):
        archives = [agent.HERE / name / 'evidence.zip' for name in ('codex', 'round-01', 'round-02')]
        result = subprocess.run([sys.executable, '-X', 'utf8', agent.HERE / 'verify.py', *archives],
                                cwd=self.root, capture_output=True, encoding='utf8', timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count('"answers_matching": 5'), len(archives))

    def test_wrong_answer_not_a_cli_failure(self):
        answers = verify.parse(self.files['answers.json'])
        answers['T4']['shortfall'] = 0
        answers['T3']['wiring'] = 0  # booleans and integers must not compare equal
        scores = verify.evaluate({**self.files, 'answers.json': agent.json_bytes(answers)}, self.refs)
        self.assertEqual(scores['cli_replayed'], 5)
        self.assertEqual(scores['answers_matching'], 3)
        self.assertEqual(scores['tasks']['T4']['discrepancies'], ['shortfall'])

    def test_reject_changed_or_extra_artifacts_even_after_rehash(self):
        for path in (next(n for n in self.files if n.endswith('wiring.csv')),
                     'T3/out/solve-20000101-000000-000000/wiring.csv', 'T1/stdout.txt'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                verify.evaluate({**self.files, path: b'modified'}, self.refs)

    def test_reject_false_record(self):
        for key, value in [('exit_code', 0), ('task', 'T5'), ('argv', ['echo', 'done']),
                           ('ended', '2000-01-01T00:00:00+00:00')]:
            meta = verify.parse(self.files['T1/command.json'])
            meta[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify.evaluate({**self.files, 'T1/command.json': agent.json_bytes(meta)}, self.refs)

    def test_provenance(self):
        with ZipFile(self.sample) as original:
            for field in ('baseline', 'files', 'evidence'):
                dest = self.root / (field + '.zip')
                m = verify.parse(original.read('manifest.json'))
                m[field] = 'other'
                with ZipFile(dest, 'w') as z:
                    z.writestr('manifest.json', agent.json_bytes(m))
                    for name, raw in self.files.items():
                        z.writestr(name, raw)
                with self.assertRaises(ValueError):
                    verify.read_zip(dest)

    def test_portable_kits_and_no_overwrite(self):
        for name in ('EEMind-P13', 'P13-review'):
            with ZipFile(agent.HERE / (name + '.zip')) as z:
                z.extractall(self.root)
        runner = self.root / 'EEMind-P13'
        grader = self.root / 'P13-review'
        for file in ('verify.py', 'tools/judge.py', 'codex', 'answers.json', 'run'):
            self.assertFalse((runner / file).exists())
        self.assertEqual(agent.inputs(runner), agent.provenance()['files'])
        for folder, files in [(runner, ['PROMPT.md', 'agent.py', 'answer-template.json']),
                              (grader, ['agent.py'])]:
            for name in files:
                self.assertEqual((folder / name).read_bytes(), agent.normalized((agent.HERE / name).read_bytes()))

        def run(*args, cwd=runner):
            return subprocess.run([sys.executable, '-B', '-X', 'utf8', *args], cwd=cwd,
                                  capture_output=True, encoding='utf8', timeout=45)
        for task, (_, system, scope, code, _) in verify.TASKS.items():
            args = ['agent.py', task, 'solve' if scope else 'topology', '--system', system]
            if scope:
                args.extend(['--constraints', scope])
            result = run(*args)
            self.assertEqual(result.returncode, code, result.stderr)
        self.assertNotEqual(run(*args).returncode, 0)
        answers = verify.parse(self.files['answers.json'])
        answers.update(provider='fixture', model='fixture', agent='fixture', collection='unit test')
        (runner / 'run/answers.json').write_bytes(agent.json_bytes(answers))
        result = run('agent.py', 'finish')
        self.assertEqual(result.returncode, 0, result.stderr)
        result = run('verify.py', runner / 'evidence.zip', cwd=grader)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['answers_matching'], 5)
        self.assertNotEqual(run('agent.py', 'finish').returncode, 0)
        (runner / 'examples/phase2/upgrade.json').write_bytes(b'{}')
        self.assertIn('已变化', run('agent.py', 'T1', 'topology', '--system', 'upgrade').stderr)
