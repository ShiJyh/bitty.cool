import re
import zipfile
from pathlib import Path

from bitty_face import tokens

MODEL = Path(__file__).parents[3] / "hardware" / "cad" / "bitty.FCStd"


def test_the_cad_models_face_matches_the_tokens() -> None:
    # The model's Params sheet holds the screen art's shapes; the build macro
    # takes them from the tokens, so a model saved before a change to them
    # needs rebuilding (hardware/cad/README.md).
    document = zipfile.ZipFile(MODEL).read("Document.xml").decode()
    params = {
        alias: content
        for content, alias in re.findall(
            r'<Cell address="[A-Z]+\d+"[^>]*content="([^"]*)"[^>]*alias="(icon_\w+)"',
            document,
        )
    }
    (brow_l1, brow_l2), (brow_r1, brow_r2) = tokens.LEFT_BROW, tokens.RIGHT_BROW
    expected = {
        "icon_eye_w": tokens.EYE_WIDTH,
        "icon_eye_h": tokens.EYE_HEIGHT,
        "icon_eye_r": tokens.EYE_RADIUS,
        "icon_eye_y": tokens.EYE_TOP,
        "icon_eye_lx": tokens.EYE_LEFTS[0],
        "icon_eye_rx": tokens.EYE_LEFTS[1],
        "icon_brow_w": tokens.BROW_WIDTH,
        "icon_brow_l_x1": brow_l1[0],
        "icon_brow_l_x2": brow_l2[0],
        "icon_brow_l_y": brow_l1[1],
        "icon_brow_r_x1": brow_r1[0],
        "icon_brow_r_y1": brow_r1[1],
        "icon_brow_r_x2": brow_r2[0],
        "icon_brow_r_y2": brow_r2[1],
    }

    assert {alias: params.get(alias) for alias in expected} == {
        alias: str(value) for alias, value in expected.items()
    }
