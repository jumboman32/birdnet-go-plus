# Species fact sources

Detection details load species-specific facts from an offline catalog. Curated facts are prioritized; other entries are short excerpts from species descriptions or articles. Facts are in English and marked with `lang="en"`. Interface labels are localized.

Sources:

- [BirdNET+ Taxonomy v0.5-Nov2026](https://birdnet.cornell.edu/taxonomy/download): worldwide species descriptions, scientific-name aliases, and original Wikipedia links. Dataset license: [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
- [Wikipedia](https://en.wikipedia.org/): attributed species article excerpts under CC BY-SA 4.0. The UI links to the actual article and license. Excerpts are selected for natural history, behavior, unusual adaptations, and records; they are not generated claims.
- Curated entries in `species-facts-curated.json` contain independently phrased facts and their individual reference URLs, including Cornell Lab / All About Birds, wildlife agencies, and conservation organizations.

The data files in `species-facts/` are an attributed derivative of the datasets above, distributed under CC BY-SA 4.0. This data license does not change the application's code license. `coverage.json` records source version, source checksum, counts, and species still missing usable sourced facts. Generated/LLM-only source descriptions are excluded. Missing source material is never replaced with a claim about a different species or with generic feather trivia.

Rebuild from the repository root using Python 3:

```sh
python tools/build_species_facts.py --refresh
```

The builder caches downloaded source responses under the ignored `.cache/` directory. Without `--refresh`, it reuses the cached taxonomy snapshot. Requests are bounded and paced; HTTP 429 responses respect `Retry-After`. Taxonomy version changes require reviewing the version and source licensing in the builder. It never reads or modifies detection databases.

```sh
python -m unittest discover -s tools -p test_build_species_facts.py
cd frontend
npx prettier --write src/lib/data/species-facts/*.json src/lib/data/species-facts-curated.json
npm run check:all
npm test -- --run src/lib/utils/birdFunFacts.test.ts src/lib/desktop/views/DetectionDetail.test.ts
```
