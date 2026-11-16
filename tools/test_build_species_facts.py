"""Tests for selecting source-backed natural-history excerpts."""
import importlib.util
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location('builder', Path(__file__).with_name('build_species_facts.py'))
BUILDER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BUILDER)

class FactSelectionTest(unittest.TestCase):
    def test_prioritizes_unusual_behavior_over_taxonomy(self):
        text = 'The example bird is a species of bird in the family Exampleidae. It is the only parrot that sleeps in underground burrows during winter. It eats seeds and fruit from nearby trees every day.'
        facts = BUILDER.select_facts(text)
        self.assertIn('only parrot', facts[0])
        self.assertNotIn('family Exampleidae', ' '.join(facts))

    def test_preserves_qualifiers_and_complete_sentences(self):
        text = 'This species may sometimes imitate the calls of predators when feeding near other birds. Its diet includes seeds, fruit and small insects during the breeding season.'
        facts = BUILDER.select_facts(text)
        self.assertIn('may sometimes imitate', facts[0])
        self.assertTrue(all(fact.endswith('.') for fact in facts))

    def test_rejects_markup_fragments_and_empty_content(self):
        self.assertEqual(BUILDER.select_facts(''), [])
        self.assertEqual(BUILDER.select_facts('== Breeding ==\nA <script>bad</script> sentence about feeding young birds in nests.'), [])

if __name__ == '__main__':
    unittest.main()
