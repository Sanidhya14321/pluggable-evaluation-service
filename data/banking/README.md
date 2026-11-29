# Banking data for the Part 4 chatbot (staged in Part 2b)

Real banking queries for the scoped bank-FAQ chatbot (Option B, Part 4). There is no chatbot
code yet; this folder only stages the data.

```bash
python scripts/data/fetch_banking_data.py           # download at pinned commits, build the files below
python scripts/data/fetch_banking_data.py --check   # rebuild in a temp dir; exit 1 unless byte-identical
```
The outputs are deterministic for a given `EVAL_SEED` (default 42). `manifest.json` pins every
input file and output by sha256.

| file | what |
|---|---|
| `intents.json` | All 77 BANKING77 intents grouped into 10 scope areas, each marked `in_scope` (50) or held out (27) |
| `scope_draft.md` | A **draft** written scope for the bank-FAQ bot. Review it in Part 4 |
| `seed_utterances.jsonl` | 55 seeds: 30 `in_scope` (all 10 areas), 15 `id_oos`, 10 `ood`. Each row has `id, text, label, source, dataset, intent, scope_area` |

Every row has `source: "dataset"`: the text was written by the dataset authors, not generated.

## Sources, licences and citations
- **BANKING77**: <https://github.com/PolyAI-LDN/task-specific-datasets> @ `57ec275d`, **CC BY 4.0**
  (verified from its LICENSE file). Hugging Face mirror: `PolyAI/banking77` @ `18469841`, same
  licence. Used for the in-scope and in-domain-out-of-scope (`id_oos`) utterances.
  > Casanueva, Temčinas, Gerz, Henderson, Vulić. *Efficient Intent Detection with Dual Sentence
  > Encoders.* NLP4ConvAI Workshop, ACL 2020. arXiv:2003.04807
- **CLINC150**: <https://github.com/clinc/oos-eval> @ `828f8093`, **CC BY 3.0 Unported**
  (verified from its LICENSE file). Used for the general out-of-domain (`ood`) queries.
  > Larson et al. *An Evaluation Dataset for Intent Classification and Out-of-Scope Prediction.*
  > EMNLP-IJCNLP 2019.
- **BANKING77-OOS**: <https://github.com/jianguoz/Few-Shot-Intent-Detection> @ `fa955331`. That
  repository **states no licence**, so none of its files are redistributed.
  - We read it only to learn *which* 27 BANKING77 intents it holds out as in-domain-but-out-of-scope.
  - The `id_oos` utterances themselves come from BANKING77 (CC BY 4.0), the same utterances
    BANKING77-OOS builds its ID-OOS split from.
  > Zhang, Hashimoto, Wan, Liu, Xiong, Yu. *Are Pretrained Transformers Robust in Intent
  > Classification? A Missing Ingredient in Evaluation of Out-of-Scope Intent Detection.*
  > NLP4ConvAI Workshop, ACL 2022. arXiv:2106.04564

Changes made: utterances are selected and labelled; the text is unchanged.

## Scope labels need human review (Part 4)
`in_scope: false` uses the **dataset's** held-out split, not a product decision. For example,
`lost_or_stolen_card`, `compromised_card` and `pin_blocked` are held out, but a real bank-FAQ bot
would normally have to handle them. See `scope_draft.md` → Review notes.
