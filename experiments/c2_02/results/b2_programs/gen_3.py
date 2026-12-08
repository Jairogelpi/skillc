import re
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.svm import LinearSVC
from scipy.sparse import hstack

LABELS = ["LLM", "trapped_ion_and_qc", "black_hole", "DNA", "music_history"]

# Keyword priors (domain knowledge) to complement the small training set.
KEYWORDS = {
    "LLM": [
        "language model", "llm", "llms", "transformer", "gpt", "prompt", "fine-tuning",
        "finetuning", "token", "bert", "instruction", "chatgpt", "attention", "pretrain",
        "benchmark", "reasoning", "hallucination", "neural", "in-context", "rlhf",
        "alignment", "llama", "generation", "nlp", "embedding",
    ],
    "trapped_ion_and_qc": [
        "trapped ion", "ion trap", "qubit", "qubits", "quantum comput", "paul trap",
        "gate fidelity", "entangl", "laser cooling", "rabi", "quantum gate", "hyperfine",
        "phonon", "ytterbium", "calcium ion", "beryllium", "decoherence", "quantum",
        "ions", "motional mode", "ion", "superconducting qubit", "error correction",
    ],
    "black_hole": [
        "black hole", "black holes", "event horizon", "schwarzschild", "hawking",
        "kerr", "accretion", "gravitational", "singularity", "spacetime", "galactic",
        "quasar", "agn", "relativity", "horizon", "astrophys", "x-ray binar", "cosmolog",
        "gravity", "entropy", "lensing", "pulsar", "neutron star",
    ],
    "DNA": [
        "dna", "genome", "genomic", "nucleotide", "base pair", "gene", "rna", "sequencing",
        "chromosome", "polymerase", "plasmid", "protein", "helix", "mutation", "bacteria",
        "double-stranded", "cell", "nucleic", "replication", "biolog", "enzyme", "crispr",
        "methylation", "oligonucleotide", "origami",
    ],
    "music_history": [
        "music", "musical", "composer", "symphony", "opera", "baroque", "renaissance",
        "medieval", "classical", "century", "orchestra", "song", "melody", "harmony",
        "jazz", "concert", "instrument", "piano", "musicolog", "album", "singer",
        "chant", "notation", "genre", "audio", "beethoven", "bach", "mozart", "lyrics",
        "artist", "listening",
    ],
}


def _clean(t):
    t = t.lower()
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"\s+", " ", t)
    return t


def _kw_features(texts):
    rows = []
    for t in texts:
        tl = _clean(t)
        n = max(len(tl), 1)
        row = []
        for lab in LABELS:
            c = 0
            for k in KEYWORDS[lab]:
                c += tl.count(k)
            row.append(c)
        row = np.array(row, dtype=float)
        # density per 1000 chars, log-scaled, plus normalized share
        dens = np.log1p(row * 1000.0 / n)
        share = row / (row.sum() + 1e-9)
        rows.append(np.concatenate([dens, share]))
    return np.array(rows)


def _kw_predict(texts):
    f = _kw_features(texts)
    return f[:, 5:]  # shares


def fit_and_predict(train_texts, train_labels, test_texts):
    train_c = [_clean(t) for t in train_texts]
    test_c = [_clean(t) for t in test_texts]

    if not test_c:
        return []

    classes = sorted(set(train_labels))

    wv = TfidfVectorizer(
        ngram_range=(1, 2), sublinear_tf=True, min_df=1, max_df=0.8,
        stop_words="english", max_features=60000,
    )
    cv = TfidfVectorizer(
        analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=2,
        max_features=60000,
    )
    Xw = wv.fit_transform(train_c)
    Xc = cv.fit_transform(train_c)
    X = hstack([Xw, Xc]).tocsr()
    Tw = wv.transform(test_c)
    Tc = cv.transform(test_c)
    T = hstack([Tw, Tc]).tocsr()

    svm = LinearSVC(C=1.0, class_weight="balanced")
    svm.fit(X, train_labels)
    s = svm.decision_function(T)
    if s.ndim == 1:
        s = np.vstack([-s, s]).T
    # standardize scores per row
    s = (s - s.mean(axis=1, keepdims=True)) / (s.std(axis=1, keepdims=True) + 1e-9)

    lr = LogisticRegression(C=20, max_iter=2000, class_weight="balanced")
    lr.fit(X, train_labels)
    p = lr.predict_proba(T)
    p = (p - p.mean(axis=1, keepdims=True)) / (p.std(axis=1, keepdims=True) + 1e-9)

    # keyword prior aligned to the classes order
    kw = _kw_predict(test_c)
    idx = [LABELS.index(c) for c in classes]
    kw = kw[:, idx]
    kw = (kw - kw.mean(axis=1, keepdims=True)) / (kw.std(axis=1, keepdims=True) + 1e-9)

    score = 1.0 * s + 0.7 * p + 0.6 * kw
    preds = [classes[i] for i in np.argmax(score, axis=1)]
    return preds
