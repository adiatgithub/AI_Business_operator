"""Small, auditable multinomial Naive Bayes model for English sales inquiries."""
import math
import re
from collections import Counter

TRAIN = {
    "sales": [
        "book a demo of your crm for our team",
        "schedule a call to discuss automation",
        "can we get pricing and a quote",
        "we want to buy a plan this month",
        "need a consultation about our sales pipeline",
        "looking for a solution to automate lead follow up",
        "interested in your service please contact me",
        "request a trial for my company",
    ],
    "support": [
        "cannot log in to my account",
        "help me reset my password",
        "billing problem with my invoice",
        "the app is broken please fix this error",
        "need support for a bug",
        "my payment failed please help",
        "how can i cancel my subscription",
        "refund my order",
    ],
    "other": [
        "apply for a job",
        "are you hiring interns",
        "please review my resume",
        "i sell marketing lists",
        "buy backlinks from us",
        "offer seo services for your website",
        "looking for an internship",
        "where is your office",
    ],
}


def tokens(message):
    return re.findall(r"[a-z]{3,}", message.lower())


counts = {key: Counter(tokens(" ".join(rows))) for key, rows in TRAIN.items()}
vocab = set().union(*counts.values())
ALPHA = 0.25


def classify(message):
    words = set(tokens(message)) & vocab
    scores = {
        key: sum(math.log((counter[w] + ALPHA) / (counter.total() + ALPHA * len(vocab))) for w in sorted(words))
        for key, counter in counts.items()
    }
    top, second, _ = sorted(scores, key=scores.get, reverse=True)
    if scores[top] - scores[second] < math.log(2):
        return "uncertain"
    return top
