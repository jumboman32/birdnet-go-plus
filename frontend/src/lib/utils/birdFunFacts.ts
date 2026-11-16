/** A short sourced natural-history fact, bundled for offline use. */
export interface SpeciesFunFact {
  text: string;
  sourceName: string;
  sourceUrl: string;
  excerpt: boolean;
  licenseUrl?: string;
}

const factShards = new Map(
  Object.entries(
    import.meta.glob<unknown>('../data/species-facts/[a-z].json', { import: 'default' })
  )
);

function isFact(value: unknown): value is SpeciesFunFact {
  if (typeof value !== 'object' || value === null) return false;
  return (
    'text' in value &&
    typeof value.text === 'string' &&
    'sourceName' in value &&
    typeof value.sourceName === 'string' &&
    'sourceUrl' in value &&
    typeof value.sourceUrl === 'string' &&
    value.sourceUrl.startsWith('https://') &&
    'excerpt' in value &&
    typeof value.excerpt === 'boolean' &&
    (!('licenseUrl' in value) ||
      (typeof value.licenseUrl === 'string' && value.licenseUrl.startsWith('https://')))
  );
}

/** Load only the relevant alphabetical shard; never substitute a different species or a generic fact. */
export async function getBirdFunFacts(scientificName: string): Promise<SpeciesFunFact[]> {
  const key = scientificName.trim().toLowerCase();
  const initial = key.at(0);
  if (!initial || !/^[a-z]$/.test(initial)) return [];
  const load = factShards.get(`../data/species-facts/${initial}.json`);
  if (!load) return [];
  const shard = await load();
  if (typeof shard !== 'object' || shard === null || !Object.hasOwn(shard, key)) return [];
  const entry: unknown = Reflect.get(shard, key);
  if (
    typeof entry !== 'object' ||
    entry === null ||
    !('facts' in entry) ||
    !Array.isArray(entry.facts)
  )
    return [];
  return entry.facts.filter(isFact);
}
