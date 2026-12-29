"""Offline fixtures for the operator update round."""
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent/'update'))
import round_pipeline as pipeline
from round_inputs import display_fields, group_added_images, group_images, scene_rows, read, texture_index, texture_matches


class RoundTest(unittest.TestCase):
    def test_resume_completed_and_pending_acquisition(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(pipeline, 'command') as command:
            out = Path(tmp)
            args = SimpleNamespace(current=None, config=out/'config.json')
            remote = out/'remote'
            remote.mkdir()
            (remote/'ablist.json').touch()
            (remote/'acquisition-final.jsonl').touch()
            self.assertEqual(pipeline.acquisition(args, out, out), remote)
            command.assert_not_called()
            pending = remote/'pending.json'
            pending.touch()
            args.current = remote
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                pipeline.acquisition(args, out, out)
            command.assert_not_called()
            args.current = None
            command.side_effect = lambda *unused: pending.unlink()
            self.assertEqual(pipeline.acquisition(args, out, out), remote)
            self.assertNotIn('--refresh-manifest', command.call_args.args)
            (remote/'acquisition-final.jsonl').unlink()
            command.side_effect = None
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                pipeline.acquisition(args, out, out)
            self.assertIn('--refresh-manifest', command.call_args.args)

    def test_preserve_interrupted_round_and_block_completed(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp).resolve()
            for name in ('impact', 'inputs', 'common', 'battle', 'remote', 'manual'):
                (out/name).mkdir()
                (out/name/'proof').write_text(name)
            (out/'REPORT_KO.md').touch()
            with self.assertRaisesRegex(ValueError, 'protect round inputs'):
                pipeline.isolate_interrupted(out, [out/'common/proof'])
            self.assertTrue((out/'battle/proof').exists())
            pipeline.isolate_interrupted(out, [out/'remote', out/'manual/proof'])
            saved, = out.glob('.interrupted-*')
            for name in ('impact', 'inputs', 'common', 'battle'):
                self.assertEqual((saved/name/'proof').read_text(), name)
                self.assertFalse((out/name).exists())
            self.assertTrue((saved/'REPORT_KO.md').exists())
            for name in ('remote', 'manual'):
                self.assertTrue((out/name/'proof').is_file())
            (out/'report.json').touch()
            (out/'battle').mkdir()
            with self.assertRaisesRegex(ValueError, 'new local round'):
                pipeline.isolate_interrupted(out, [])
            self.assertTrue((out/'battle').exists())

    def test_nested_text_only(self):
        tree = {'group': [{'m_Text': '表示', 'id': '識別子'}, {'title': '  '}, {'label': 'OK'}]}
        self.assertEqual(list(display_fields(tree)), [('/group/0/m_Text', '表示'), ('/group/2/label', 'OK')])

    def test_positional_and_unique_matches(self):
        cols = ['Command', 'Text']
        def row(i, jp, hold=False):
            return dict(grid_index=0, header_row_index_0based=0, row_index_0based=i,
                        source_cells=['say', jp], serialized_row_index=None, row_id=str(i),
                        review_id='r1', ko=None if hold else '기존', hold=hold)
        approved = dict(headers=[dict(grid_index=0, header_row_index_0based=0, grid_name='a', columns=cols)],
                        rows=[row(1,'a'), row(2,'b'), row(3,'c',True), row(4,'d'), row(5,'d')])
        tree = dict(m_Name='a.book', importGridList=[dict(name='a', rows=[cols]+[
            ['say', jp] for jp in ('a', 'x', 'b', 'c', 'x', 'd')])])
        result = scene_rows(tree, 'new', approved)
        self.assertEqual([r['decision'] for r in result],
                         ['exact', 'translate', 'moved', 'hold', 'translate', 'translate'])
        self.assertEqual(result[2]['ko'], '기존')
        self.assertNotIn('ko', result[-1])
        tree['importGridList'][0]['name'] = 'other'
        self.assertTrue(all(r['decision'] == 'translate' for r in scene_rows(tree, 'new', approved)))

    def test_image_locations(self):
        parent = dict(id='a', kind='texture', name='banner', pixel='full', width=32, height=16,
                      decision='known_source', rules=['a1'])
        sprite = dict(parent, id='b', kind='sprite', pixel='crop', texture_id='a', decision='inspect', rules=[])
        rows = [parent, sprite, dict(sprite, width=24), dict(sprite, texture_id='other'),
                dict(sprite, pixel='old'), dict(sprite, decision='excluded'), dict(sprite, pixel='full')]
        group_images(rows, {('sprite', 'banner', 32, 16, 'old')})
        self.assertEqual([r['decision'] for r in rows], ['known_source', 'known_texture', 'inspect',
                         'inspect', 'existing_pixels', 'excluded', 'known_pixels'])

    def test_texture_requires_matching_bytes_pixels_and_one_unconditional_output(self):
        key = ('label', 32, 16)
        proof = dict(name='label', width=32, height=16, region=[0,0,32,16,0,0,0],
                     evidence='texture:raw', rgba_sha256=['pixels', 'gpu'])
        entry = dict(kind='texture', id='id', name='label', width=32, height=16, sha256='ko',
                     context_suffixes=[], source_textures=[proof])
        choices = texture_index([entry])[key]
        self.assertEqual(texture_matches(choices, 'raw', 'pixels'), ['id'])
        self.assertFalse(texture_matches(choices, 'raw', 'different'))
        self.assertFalse(texture_matches(choices, 'other', 'pixels'))
        for change in [dict(context_suffixes=['Page']), dict(kind='sprite'), dict(width=64),
                       dict(source_textures=[dict(proof, region=[0,0,16,16,0,0,0])])]:
            self.assertFalse(texture_matches(texture_index([dict(entry, **change)])[key], 'raw', 'pixels'))
        ambiguous = texture_index([entry, dict(entry, id='other', sha256='different')])
        self.assertFalse(texture_matches(ambiguous[key], 'raw', 'pixels'))

    def test_observations_do_not_hide_changed_art_or_override_exclusions(self):
        parent = dict(id='a', kind='texture', name='icon', pixel='full', width=32, height=16,
                      decision='inspect', rules=[])
        sprite = dict(parent, id='b', kind='sprite', pixel='crop', texture_id='a')
        rows = [parent, sprite, dict(sprite, pixel='changed'), dict(sprite, width=31),
                dict(parent, id='c', pixel='different'), dict(parent, id='d', name='other'),
                dict(sprite, decision='excluded'), dict(sprite, texture_id='missing')]
        notes = {('icon', 32, 16, 'full'): dict(sprite_pixel='crop', note='original')}
        group_images(rows, {('texture', 'unrelated', 32, 16, 'full')}, notes)
        self.assertEqual([r['decision'] for r in rows], ['observed_original'] * 2 + ['inspect'] * 4 +
                         ['excluded', 'inspect'])
        self.assertFalse(any(r['rules'] for r in rows))

    def test_repeated_icon_alias_does_not_hide_a_redesign(self):
        previous = {('texture', name, 16, 16, 'same') for name in ['a','b']}
        previous.add(('texture','replaced',16,16,'old'))
        def classify(name, pixel='same', protected=()):
            row = dict(kind='texture', id='x', name=name, pixel=pixel, width=16, height=16,
                       decision='inspect', rules=[])
            group_images([row], previous, {}, protected)
            self.assertFalse(row['rules'])
            return row['decision']
        self.assertEqual(classify('new'), 'existing_alias')
        self.assertEqual(classify('a'), 'existing_pixels')
        self.assertEqual(classify('replaced'), 'inspect')
        self.assertEqual(classify('new', 'changed'), 'inspect')
        self.assertEqual(classify('new', protected={'new'}), 'inspect')
        self.assertEqual(classify('new', protected={'b'}), 'inspect')
        previous.remove(('texture','b',16,16,'same'))
        self.assertEqual(classify('new'), 'inspect')

    def test_added_bundle_icon_requires_an_unchanged_peer(self):
        stable = dict(id='a', kind='texture', name='cursor', pixel='same', width=8, height=16,
                      decision='existing_pixels', bundle='prior')
        new = dict(stable, id='b', decision='inspect', bundle='added')
        rows = [stable, new, dict(new, bundle='changed'), dict(new, name='other'),
                dict(new, width=32), dict(new, pixel='other'),
                dict(new, id='c', kind='sprite', decision='inspect_with_texture', texture_id='b'),
                dict(new, decision='excluded')]
        group_added_images(rows, {'added'}, ())
        self.assertEqual([r['decision'] for r in rows], ['existing_pixels']*2 + ['inspect']*5 + ['excluded'])
        self.assertEqual(new['same_as'], 'a')

    def test_independent_canvas_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name, keys in [('old','abc'), ('new','abd'), ('decisions','b')]:
                pipeline.dump(folder/(name+'.json'), dict(entries=[
                    dict(name=k, canvas_sha256=k+name, file=name+'/'+k) for k in keys]))
            self.assertEqual(pipeline.common_changes(folder), 3)
            self.assertEqual([r['decision'] for r in read(folder/'unbound.json')],
                             ['changed_canvas', 'added', 'removed'])

    def test_deleted_and_indirect(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/'inputs').mkdir()
            index = folder/'containers.jsonl'
            pipeline.dump(index, dict(name='a'*32+'foo', types={}, paths=[]))
            with patch.object(pipeline.impact, 'atlas_label', return_value='common'), \
                    patch.object(pipeline.impact, 'lines', return_value=[read(index)]):
                targets, before, after = pipeline.plans(folder, folder, index,
                    {'gone': {'status': 'removed'}}, folder)
            self.assertFalse(targets)
            self.assertEqual(before, after)
            self.assertIn('gone', read(folder/'inputs/removed.json'))
