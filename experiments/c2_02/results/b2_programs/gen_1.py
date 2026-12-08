import re
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

LEXICON = {
    "LLM": [
        r"large language models?", r"\bllms?\b", r"language models?", r"\bgpt(?:-?\d)?\b", r"chatgpt",
        r"transformers?", r"\bprompt(?:s|ing)?\b", r"fine-?tun\w*", r"in-context", r"hallucinat\w*",
        r"\brlhf\b", r"instruction[- ]tun\w*", r"\btokens?\b", r"tokeniz\w*", r"self-attention",
        r"\battention\b", r"\bbert\b", r"llama", r"benchmarks?", r"chain-of-thought", r"reasoning",
        r"pre-?train\w*", r"neural", r"\bnlp\b", r"natural language", r"retrieval[- ]augmented",
        r"\brag\b", r"alignment", r"agents?", r"embeddings?", r"gemini", r"claude", r"openai",
        r"deep learning", r"generative ai", r"foundation models?", r"decoder", r"inference",
    ],
    "trapped_ion_and_qc": [
        r"trapped[- ]ions?", r"\bions?\b", r"paul trap", r"ion traps?", r"qubits?", r"quantum comput\w*",
        r"quantum gates?", r"entangle\w*", r"quantum error", r"laser cooling", r"rabi", r"superconducting",
        r"quantum information", r"quantum simulat\w*", r"\bquantum\b", r"hyperfine", r"phonons?",
        r"motional", r"sideband", r"decoheren\w*", r"fidelity", r"\bcirq\w*", r"hamiltonian",
        r"calcium", r"ytterbium", r"beryllium", r"\bgates?\b", r"superposition", r"shor", r"grover",
        r"photonic", r"cavity", r"spin", r"qudits?", r"quantum algorithm\w*", r"\bnisq\b",
    ],
    "black_hole": [
        r"black[- ]holes?", r"event horizons?", r"hawking", r"schwarzschild", r"\bkerr\b", r"accretion",
        r"gravitational waves?", r"singularit\w*", r"quasars?", r"\bagn\b", r"space-?time", r"\bligo\b",
        r"general relativity", r"horizon", r"galax\w*", r"stellar", r"neutron stars?", r"astrophysic\w*",
        r"binary", r"cosmolog\w*", r"entropy", r"bekenstein", r"information paradox", r"geodesics?",
        r"supermassive", r"\bmetric\b", r"relativistic", r"curvature", r"gravity", r"gravitational",
        r"jets?", r"photon ring", r"event horizon telescope", r"sagittarius", r"x-ray",
    ],
    "DNA": [
        r"\bdna\b", r"\brna\b", r"nucleotides?", r"genom\w*", r"base pairs?", r"sequenc\w*", r"double helix",
        r"origami", r"nanopores?", r"polymerase", r"plasmids?", r"\bgenes?\b", r"genetic\w*", r"chromatin",
        r"chromosom\w*", r"nucleosomes?", r"replication", r"strands?", r"helix", r"helical", r"hybridization",
        r"oligonucleotides?", r"protein", r"proteins", r"\bpcr\b", r"mutations?", r"biolog\w*", r"cells?",
        r"melting", r"persistence length", r"stranded", r"supercoil\w*", r"enzymes?", r"molecular",
        r"base[- ]pair", r"codon", r"gel electrophoresis", r"bacteri\w*", r"crispr",
    ],
    "music_history": [
        r"music\w*", r"compos(?:er|ers|ition|itions|ed)\b", r"symphon\w*", r"operas?", r"baroque", r"medieval",
        r"renaissance", r"chants?", r"gregorian", r"harmon\w*", r"concertos?", r"musicolog\w*", r"melod\w*",
        r"orchestra\w*", r"notation", r"beethoven", r"\bbach\b", r"mozart", r"haydn", r"chopin", r"wagner",
        r"schubert", r"brahms", r"vivaldi", r"handel", r"songs?", r"piano", r"jazz", r"instruments?",
        r"genres?", r"audio", r"singers?", r"vocal", r"rhythm\w*", r"classical", r"romantic", r"century",
        r"history", r"historical", r"church", r"sonatas?", r"folk", r"lyrics", r"playlist", r"listening",
        r"guitar", r"violin", r"tempo", r"pitch", r"artists?", r"album", r"culture", r"cultural",
    ],
}

# Weights: highly specific terms count more
STRONG = {
    "LLM": [r"large language models?", r"\bllms?\b", r"language models?", r"\bgpt", r"chatgpt", r"in-context",
            r"hallucinat\w*", r"\brlhf\b", r"instruction[- ]tun\w*", r"prompt"],
    "trapped_ion_and_qc": [r"trapped[- ]ions?", r"paul trap", r"ion traps?", r"qubits?", r"quantum comput\w*",
                           r"quantum gates?", r"laser cooling", r"sideband"],
    "black_hole": [r"black[- ]holes?", r"event horizons?", r"hawking", r"schwarzschild", r"\bkerr\b",
                   r"accretion", r"gravitational waves?"],
    "DNA": [r"\bdna\b", r"nucleotides?", r"double helix", r"origami", r"nanopores?", r"base pairs?",
            r"oligonucleotides?", r"genom\w*"],
    "music_history": [r"music\w*", r"symphon\w*", r"operas?", r"baroque", r"musicolog\w*", r"composers?",
                      r"gregorian", r"concertos?", r"beethoven", r"mozart", r"\bbach\b"],
}

_COMPILED = {}
for _lab, _terms in LEXICON.items():
    strong = set(STRONG.get(_lab, []))
    _COMPILED[_lab] = [(re.compile(t), 3.0 if t in strong else 1.0) for t in _terms]


def _kw_scores(text, labels):
    t = text.lower()
    out = np.zeros(len(labels))
    for i, lab in enumerate(labels):
        s = 0.0
        for rx, w in _COMPILED.get(lab, []):
            c = len(rx.findall(t))
            if c:
                s += w * np.log1p(c)
        out[i] = s
    return out


def _softmax(z, T=1.0):
    z = z / T
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def fit_and_predict(train_texts, train_labels, test_texts):
    labels = sorted(set(train_labels))
    default = "music_history" if "music_history" in labels else labels[-1]
    if not test_texts:
        return []

    # Pseudo-documents from lexicons to regularize the small training set
    aug_texts, aug_labels = list(train_texts), list(train_labels)
    for lab in labels:
        if lab in LEXICON:
            words = [re.sub(r"\\b|\(\?:[^)]*\)|\\w\*|\?|\\", "", t) for t in LEXICON[lab]]
            words = [re.sub(r"[^a-z0-9\- ]", "", w) for w in words]
            aug_texts.append(" ".join(words * 3))
            aug_labels.append(lab)

    # ML component
    vec = TfidfVectorizer(sublinear_tf=True, stop_words="english", ngram_range=(1, 2),
                          min_df=1, max_df=0.9, max_features=60000, lowercase=True)
    try:
        Xtr = vec.fit_transform(aug_texts)
        Xte = vec.transform(test_texts)
        clf = LogisticRegression(C=20.0, max_iter=2000, random_state=0)
        clf.fit(Xtr, aug_labels)
        classes = list(clf.classes_)
        P_ml = clf.predict_proba(Xte)
        idx = [classes.index(l) for l in labels]
        P_ml = P_ml[:, idx]
    except Exception:
        P_ml = np.full((len(test_texts), len(labels)), 1.0 / len(labels))

    # Keyword component
    K = np.array([_kw_scores(t, labels) for t in test_texts])
    tot = K.sum(axis=1, keepdims=True)
    P_kw = np.where(tot > 0, K / np.maximum(tot, 1e-9), 1.0 / len(labels))
    P_kw = P_kw ** 2
    P_kw = P_kw / P_kw.sum(axis=1, keepdims=True)

    # Confidence-based mixing: trust keywords more when they have strong evidence
    conf = np.clip(tot / (tot + 15.0), 0, 1)
    w_kw = 0.35 + 0.25 * conf
    P = (1 - w_kw) * P_ml + w_kw * P_kw

    preds = []
    for i in range(len(test_texts)):
        if len(test_texts[i].strip()) == 0:
            preds.append(default)
        else:
            preds.append(labels[int(np.argmax(P[i]))])
    return preds
