# Breakdown

1. Pin nfcorpus, scidocs and fiqa to a commit of the mteb datasets, with the sha256 of corpus.jsonl.
2. Add a load step that fetches queries.jsonl and qrels/<split>.tsv through the fetch application, and keeps them in the results data folder.
3. Update the README.
4. Test that each address names a commit.
