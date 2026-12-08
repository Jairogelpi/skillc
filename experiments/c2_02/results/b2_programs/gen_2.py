import re
import math
import numpy as np

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

# ---------------------------------------------------------------------------
# Domain knowledge: keyword lexicons (regex fragments, matched on lowercase text)
# ---------------------------------------------------------------------------
_KEYWORDS = {
    "LLM": [
        r"large language model", r"\bllms?\b", r"\bgpt[-\s]?\d*", r"chatgpt", r"transformers?\b",
        r"\bprompt(s|ing)?\b", r"fine[-\s]?tun", r"instruction[-\s]tun", r"\brlhf\b",
        r"hallucinat", r"\bbert\b", r"\btokens?\b", r"tokeniz", r"in-context", r"chain[-\s]of[-\s]thought",
        r"retrieval[-\s]augmented", r"\brag\b", r"self-attention", r"language models?", r"\bllama",
        r"pre-?train", r"\bnlp\b", r"natural language", r"reasoning", r"alignment", r"\bagents?\b",
        r"benchmark", r"neural network", r"embedding", r"\bgemini\b", r"\bclaude\b", r"\bmistral\b",
        r"decoder", r"encoder", r"multimodal", r"\bqa\b", r"question answering", r"deep learning",
    ],
    "trapped_ion_and_qc": [
        r"trapped[-\s]ions?", r"ion[-\s]traps?", r"\bqubits?\b", r"quantum comput", r"quantum gates?",
        r"paul trap", r"laser cooling", r"entangle", r"rabi", r"phonons?", r"coulomb",
        r"hyperfine", r"\b171yb", r"\b40ca", r"\b9be", r"\b43ca", r"yb\+", r"ca\+", r"quantum error",
        r"superconducting qubit", r"decoheren", r"gate fidelity", r"m[øo]lmer", r"quantum simulat",
        r"quantum information", r"quantum algorithm", r"quantum logic", r"\bion\b", r"\bions\b",
        r"motional", r"sideband", r"quantum register", r"quantum processor", r"quantum state",
        r"shor", r"qudit", r"hamiltonian", r"unitary", r"photon", r"cavity", r"spin",
    ],
    "black_hole": [
        r"black[-\s]holes?", r"event horizon", r"hawking", r"schwarzschild", r"\bkerr\b",
        r"accretion", r"singularit", r"gravitational wave", r"\bads\b", r"space-?time",
        r"general relativity", r"bekenstein", r"quasar", r"\bagn\b", r"penrose", r"tidal disruption",
        r"\bligo\b", r"horizon", r"geodesic", r"gravitational", r"galax", r"astrophys", r"stellar",
        r"supermassive", r"neutron star", r"\bmetric\b", r"cosmolog", r"curvature", r"information paradox",
        r"binary merger", r"redshift", r"\bx-ray", r"jets?\b",
    ],
    "DNA": [
        r"\bdna\b", r"nucleotides?", r"base[-\s]pairs?", r"genom", r"\bgenes?\b", r"double helix",
        r"sequenc", r"replication", r"polymerase", r"plasmid", r"chromosom", r"\brna\b",
        r"origami", r"mutation", r"methylation", r"histone", r"nucleosome", r"oligonucleotide",
        r"\bhelix\b", r"helical", r"nucleic acid", r"hybridiz", r"strand", r"\bpcr\b", r"\bcrispr",
        r"protein", r"enzyme", r"biolog", r"cell(s|ular)?\b", r"\bbases?\b", r"genetic", r"molecul",
        r"\bgc content", r"nanopore", r"damage repair",
    ],
    "music_history": [
        r"\bmusic", r"musical", r"composers?\b", r"composition", r"symphon", r"\bopera", r"baroque",
        r"medieval", r"renaissance", r"melod", r"harmon", r"orchestra", r"piano", r"\bjazz\b",
        r"\bsongs?\b", r"instruments?\b", r"rhythm", r"chant", r"notation", r"concert", r"beethoven",
        r"\bbach\b", r"mozart", r"\baudio\b", r"\bgenres?\b", r"lyrics?", r"musicolog", r"singing",
        r"guitar", r"playlist", r"\bartists?\b", r"century", r"classical", r"\bpop\b", r"\brock\b",
        r"violin", r"tonal", r"\bchords?\b", r"\bpitch", r"timbre", r"folk", r"historical",
        r"culture", r"streaming", r"album", r"vocal",
    ],
}

# Weighted: strong, highly specific terms get extra weight
_STRONG = {
    "LLM": [r"large language model", r"\bllms?\b", r"chatgpt", r"\bgpt[-\s]?\d", r"in-context", r"instruction[-\s]tun", r"hallucinat"],
    "trapped_ion_and_qc": [r"trapped[-\s]ions?", r"ion[-\s]traps?", r"\bqubits?\b", r"quantum comput", r"paul trap", r"laser cooling"],
    "black_hole": [r"black[-\s]holes?", r"event horizon", r"hawking", r"schwarzschild", r"accretion"],
    "DNA": [r"\bdna\b", r"nucleotides?", r"base[-\s]pairs?", r"double helix", r"genom", r"polymerase"],
    "music_history": [r"\bmusic", r"musical", r"composers?\b", r"symphon", r"musicolog", r"\bopera", r"baroque"],
}

_COMPILED = {k: [re.compile(p) for p in v] for k, v in _KEYWORDS.items()}
_COMPILED_STRONG = {k: [re.compile(p) for p in v] for k, v in _STRONG.items()}

_MAXCHARS = 60000


def _clean(t):
    if not isinstance(t, str):
        t = "" if t is None else str(t)
    return t[:_MAXCHARS].lower()


def _kw_scores(text, classes):
    """Return a probability-like vector from keyword hits."""
    s = np.zeros(len(classes))
    for i, c in enumerate(classes):
        if c not in _COMPILED:
            continue
        total = 0.0
        for rx in _COMPILED[c]:
            n = len(rx.findall(text))
            if n:
                total += math.log1p(n)
        for rx in _COMPILED_STRONG[c]:
            n = len(rx.findall(text))
            if n:
                total += 2.0 * math.log1p(n)
        s[i] = total
    tot = s.sum()
    if tot <= 0:
        return None
    # sharpen so that the dominant topic stands out
    s = s ** 2
    return s / s.sum()


def fit_and_predict(train_texts, train_labels, test_texts):
    classes = sorted(set(train_labels)) if train_labels else sorted(_KEYWORDS.keys())
    default_label = "music_history" if "music_history" in classes else classes[-1]

    tr = [_clean(t) for t in train_texts]
    te = [_clean(t) for t in test_texts]

    # ---- keyword component ------------------------------------------------
    kw = np.zeros((len(te), len(classes)))
    kw_has = np.zeros(len(te), dtype=bool)
    for i, t in enumerate(te):
        v = _kw_scores(t, classes)
        if v is not None:
            kw[i] = v
            kw_has[i] = True
        else:
            kw[i] = np.ones(len(classes)) / len(classes)

    # ---- ML component -----------------------------------------------------
    ml = None
    try:
        if len(tr) >= 2 and len(classes) >= 2:
            vec = TfidfVectorizer(
                lowercase=True,
                stop_words="english",
                ngram_range=(1, 2),
                sublinear_tf=True,
                min_df=1,
                max_df=0.9,
                max_features=60000,
                token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z0-9\-\+]+\b",
            )
            Xtr = vec.fit_transform(tr)
            Xte = vec.transform(te)
            clf = LogisticRegression(C=30.0, max_iter=2000, solver="lbfgs")
            clf.fit(Xtr, train_labels)
            p = clf.predict_proba(Xte)
            order = [list(clf.classes_).index(c) for c in classes]
            ml = p[:, order]
    except Exception:
        ml = None

    preds = []
    for i in range(len(te)):
        if ml is not None:
            if kw_has[i]:
                score = 0.55 * ml[i] + 0.45 * kw[i]
            else:
                score = ml[i]
        else:
            score = kw[i]
        if not kw_has[i] and ml is None:
            preds.append(default_label)
            continue
        preds.append(classes[int(np.argmax(score))])
    return preds
