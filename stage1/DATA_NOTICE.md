# Data notice

The labels in this repository annotate conversations from the StudyChat dataset (McNichols, Ikram, & Lan, 2025), released under the [Creative Commons Attribution 4.0 International License](https://creativecommons.org/licenses/by/4.0/) at https://huggingface.co/datasets/wmcnicho/StudyChat. We publish labels and identifiers only; no conversation text is included.

Each labelled turn is identified by `turn_id` = `<semester>:<chatId>:<interactionCount>`. To recover the text, join on StudyChat's `chatId` and `interactionCount` fields.

- `human_annotation/human_labels.csv`: both annotators' labels and the agreed label for the 174 pilot turns.
- `llm_annotation/validation/`: LLM labels for the pilot turns and agreement with the human labels.
- `llm_annotation/sample_manifest.csv`: the 2,243 turns in the 300-conversation sample.
- `llm_annotation/results/labels.csv`: final help-seeking and disclosure labels for the sample (the agreed human label where one exists, otherwise the LLM label).

McNichols, H., Ikram, F., & Lan, A. (2025). The StudyChat dataset: Analyzing student dialogues with ChatGPT in an artificial intelligence course (arXiv:2503.07928). arXiv. https://arxiv.org/abs/2503.07928
