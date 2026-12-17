from instapick.caption import render, write_caption
from instapick.models import Annotation, Caption
from tests.conftest import FakeClient


def test_caption_prompt_contains_location_date_and_annotation(make_candidate):
    c = make_candidate(annotation=Annotation(location="Biarritz", caption="dernier bain", tags=["surf"]))
    client = FakeClient([Caption(text="Dernier bain à Biarritz", hashtags=["surf", "biarritz"])])
    cap = write_caption(client, c)
    prompt = client.calls[0]["messages"][0]["content"]
    assert all(s in str(prompt) for s in ("Biarritz", "dernier bain", "surf", "2026-07-14"))
    assert client.calls[0]["output_config"] == {"effort": "medium"}
    assert cap.hashtags == ["surf", "biarritz"]


def test_caption_fallback_uses_annotation_and_keywords(make_candidate):
    c = make_candidate(annotation=Annotation(caption="Coucher", tags=["mer"]), keywords=["mer", "plage"])
    assert write_caption(None, c) == Caption(text="Coucher", hashtags=["mer", "plage"])


def test_caption_falls_back_on_refusal(make_candidate):
    c = make_candidate(annotation=Annotation(caption="Coucher"))
    assert write_caption(FakeClient(["refusal"]), c).text == "Coucher"


def test_hashtags_are_cleaned(make_candidate):
    c = make_candidate()
    cap = write_caption(FakeClient([Caption(text="x", hashtags=["#Mer", "belle vue", "mer", "Mer"])]), c)
    assert cap.hashtags == ["Mer", "bellevue", "mer"]


def test_render_limits_hashtags_and_length():
    out = render(Caption(text="x" * 3000, hashtags=[f"t{i}" for i in range(40)]))
    assert len(out) <= 2200 and out.count("#") <= 30


def test_render_text_blank_line_hashtags():
    assert render(Caption(text="hi", hashtags=["a", "b"])) == "hi\n\n#a #b"


def test_render_never_cuts_a_hashtag():
    tags = [f"motcle{i:02d}" for i in range(30)]
    out = render(Caption(text="x" * 3000, hashtags=tags))
    assert len(out) <= 2200 and out.endswith("#motcle29")
    assert out.split("\n\n")[1].split() == [f"#{t}" for t in tags]


def test_render_drops_whole_trailing_tags_when_tags_alone_are_too_long():
    tags = [f"{i:02d}" + "t" * 100 for i in range(30)]  # ~3100 caractères de hashtags
    out = render(Caption(text="bonjour", hashtags=tags))
    assert len(out) <= 2200
    kept = out.split("\n\n")[-1].split()
    assert kept and all(k[1:] in tags for k in kept)  # aucun tag tronqué
    assert [k[1:] for k in kept] == tags[:len(kept)]


def test_render_without_text_has_no_leading_blank_lines():
    assert render(Caption(text="", hashtags=["a", "b"])) == "#a #b"
    assert render(Caption(text="  ", hashtags=["a"])) == "#a"
    assert render(Caption(text="hi", hashtags=[])) == "hi"
