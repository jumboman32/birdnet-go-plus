import { describe, expect, it } from 'vitest';
import { getBirdFunFacts } from './birdFunFacts';

describe('sourced species fun facts', () => {
  it('matches scientific names independently of display language and surrounding whitespace', async () => {
    const facts = await getBirdFunFacts('  cyanocitta CRISTATA  ');
    expect(facts[0]?.text).toContain('not blue because of blue pigment');
    expect(facts[0]?.sourceUrl).toBe('https://www.allaboutbirds.org/guide/Blue_Jay/overview');
  });
  it('provides interesting species-specific facts beyond the former three-species list', async () => {
    const kinglet = await getBirdFunFacts('Regulus satrapa');
    const titmouse = await getBirdFunFacts('Baeolophus bicolor');
    expect(kinglet[0]?.text).toContain('-40');
    expect(titmouse[0]?.text).toContain('living animals');
    expect(kinglet.length).toBeGreaterThan(1);
  });
  it('does not substitute generic or unrelated facts for unknown names', async () => {
    expect(await getBirdFunFacts('Unknown species')).toEqual([]);
    expect(await getBirdFunFacts('')).toEqual([]);
    expect(await getBirdFunFacts('__proto__')).toEqual([]);
    expect(await getBirdFunFacts('../outside')).toEqual([]);
  });
  it('attributes worldwide species outside North America to their actual sources', async () => {
    const facts = await getBirdFunFacts('Strigops habroptilus');
    expect(facts.length).toBeGreaterThan(0);
    for (const fact of facts) {
      expect(fact.sourceUrl).toMatch(/^https:\/\//);
      expect(fact.text).not.toMatch(/Feathers do more than/);
    }
    for (const fact of facts.filter(value => value.sourceName === 'Wikipedia')) {
      expect(fact.licenseUrl).toContain('by-sa/4.0');
    }
  });
});
