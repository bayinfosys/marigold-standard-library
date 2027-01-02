# Workplan 2027-01-02-sentiment-application: sentiment application

## Goal

An application that classifies the sentiment of a text as negative, neutral or positive, and evals of the models that can do it.

## Findings

- Requires the marigold workplan sentiment-support.
- models.yaml entries of type text-eval require input and output. The
  documentation describes both as optional for all types.
- SST-2: the test split has no labels. The dev split has 872 sentences.
  The sha256 of the file is from TensorFlow Datasets.

## Decisions

1. Labels are a closed set: negative, neutral, positive. Other labels
   belong to a general classifier.
2. One response type for every model type. scores is null for language
   models.
3. A model output that is not a label is an error, 422, in the
   application. The evals score it as incorrect.
4. inference.py holds the prompt, the requests and the reading of
   outputs. The application and its evals both import it.
5. Dataset labels are converted in evals/evaluate.py.
6. Models: two BERT classifiers, and one family of language models in
   three sizes. Others are added with --add-models.

## Tasks

0000  Sentiment application

## Dropped
