"""Step 1: cleaning rules on a hand-made fixture, and the real build when the raw files exist."""

import json
from pathlib import Path

import pandas as pd
import pytest

from ml_target import data

TRAIN = """39, State-gov, 77516, Bachelors, 13, Never-married, Adm-clerical, Not-in-family, White, Male, 2174, 0, 40, United-States, <=50K
50, ?, 83311, Bachelors, 13, Married-civ-spouse, Exec-managerial, Husband, White, Male, 0, 0, 13, United-States, >50K
38, Private, 215646, HS-grad, 9, Divorced, ?, Not-in-family, White, Female, 0, 0, 40, ?, <=50K
53, Private, 234721, 11th, 7, Married-civ-spouse, Handlers-cleaners, Wife, Black, Female, 0, 0, 40, United-States, >50K
28, Private, 338409, Bachelors, 13, Married-civ-spouse, Prof-specialty, Wife, Black, Female, 0, 0, 40, Cuba, <=50K

"""  # noqa: E501
TEST = """|1x3 Cross validator
25, Private, 226802, 11th, 7, Never-married, Machine-op-inspct, Own-child, Black, Male, 0, 0, 40, United-States, <=50K.
44, Private, 160323, Some-college, 10, Married-civ-spouse, Machine-op-inspct, Husband, Black, Male, 7688, 0, 40, United-States, >50K.
"""  # noqa: E501


@pytest.fixture
def cfg(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "adult.data").write_text(TRAIN)
    (raw / "adult.test").write_text(TEST)
    return {
        "seed": 42,
        "valid_fraction": 0.4,
        "raw_dir": raw,
        "out_dir": tmp_path / "ml",
        "drop": ["fnlwgt", "education"],
        "sensitive_attributes": ["sex"],
        "protected": ["sex", "race"],
    }


def test_test_label_quirk_and_header_line_fixed(cfg):
    df = data.clean(data.read_raw(cfg["raw_dir"] / "adult.test", "test"), cfg["drop"])
    assert len(df) == 2  # the "|1x3 Cross validator" line is not a row
    assert df["y"].tolist() == [0, 1]  # ">50K." and "<=50K." parsed
    assert df["row_id"].tolist() == ["test:2", "test:3"]  # line numbers in the raw file


def test_cleaning_rules(cfg):
    df = data.clean(data.read_raw(cfg["raw_dir"] / "adult.data", "train"), cfg["drop"])
    assert len(df) == 5  # the blank line is skipped
    assert {"fnlwgt", "education", "income"}.isdisjoint(df.columns)
    assert df.loc[1, "workclass"] == "missing" and df.loc[2, "native-country"] == "missing"
    assert df.loc[0, "workclass"] == "State-gov"  # whitespace stripped
    assert df["age"].dtype == "int64" and df["y"].tolist() == [0, 1, 0, 1, 0]


def test_bad_rows_and_labels_are_errors(tmp_path):
    p = tmp_path / "x"
    p.write_text("1, 2, 3\n")
    with pytest.raises(ValueError, match="3 fields"):
        data.read_raw(p, "train")
    p.write_text(TRAIN.replace("<=50K\n", "maybe\n", 1))
    with pytest.raises(ValueError, match="unexpected income labels"):
        data.clean(data.read_raw(p, "train"), ["fnlwgt", "education"])


def test_sensitive_attributes_are_not_features(cfg):
    feats = data.features(cfg)
    assert "sex" not in feats and "race" not in feats
    assert "relationship" in feats  # a proxy for sex stays: fairness is measured, not assumed
    assert {"fnlwgt", "education", "income", "row_id", "y"}.isdisjoint(feats)


def test_build_no_test_rows_in_train_or_valid_and_reruns_identical(cfg):
    m1 = data.build(cfg)
    m2 = data.build(cfg)
    assert m1 == m2  # identical hashes, rows and rates on a rerun
    tr = pd.read_parquet(cfg["out_dir"] / "train.parquet")
    va = pd.read_parquet(cfg["out_dir"] / "valid.parquet")
    te = pd.read_parquet(cfg["out_dir"] / "test.parquet")
    assert tr["row_id"].str.startswith("train:").all()
    assert va["row_id"].str.startswith("train:").all()
    assert te["row_id"].str.startswith("test:").all()
    assert set(tr["row_id"]).isdisjoint(va["row_id"])
    assert len(tr) + len(va) == 5 and len(te) == 2


def test_load_split_guards_the_held_out_test_and_checks_hashes(cfg):
    data.build(cfg)
    with pytest.raises(PermissionError, match="held out"):
        data.load_split("test", cfg)
    assert len(data.load_split("test", cfg, allow_test=True)) == 2
    (cfg["out_dir"] / "train.parquet").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="does not match manifest"):
        data.load_split("train", cfg)


RAW = data.load_config()["raw_dir"]


@pytest.mark.skipif(not (RAW / "adult.data").exists(), reason="run scripts/data/fetch_adult.py")
def test_real_build_counts_balance_and_determinism(tmp_path, capsys):
    cfg = {**data.load_config(), "out_dir": tmp_path / "a"}
    m1 = data.build(cfg)
    m2 = data.build({**cfg, "out_dir": tmp_path / "b"})
    s1, s2 = m1["splits"], m2["splits"]
    assert {k: v["file_sha256"] for k, v in s1.items()} == {
        k: v["file_sha256"] for k, v in s2.items()
    }
    assert (s1["train"]["rows"], s1["valid"]["rows"], s1["test"]["rows"]) == (26048, 6513, 16281)
    for name, s in s1.items():
        print(f"{name}: {s['rows']} rows, {s['positive_rate']:.1%} positive")
        assert 0.23 <= s["positive_rate"] <= 0.25  # ~24% positive
    assert json.loads((tmp_path / "a" / "manifest.json").read_text())["raw_sha256"] == {
        "adult.data": "5b00264637dbfec36bdeaab5676b0b309ff9eb788d63554ca0a249491c86603d",
        "adult.test": "a2a9044bc167a35b2361efbabec64e89d69ce82d9790d2980119aac5fd7e9c05",
    }
    assert Path(cfg["raw_dir"]).name == "raw"
