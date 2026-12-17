def test_page_and_assets_are_served(api):
    html = api.get("/").text
    for el in ("gallery", "filters", "detail", "photo", "crop-frame", "preview", "retouch", "caption", "tags", "location", "save", "run"):
        assert f'id="{el}"' in html
    assert api.get("/static/app.js").status_code == 200 and api.get("/static/style.css").status_code == 200
    assert 'lang="fr"' in html
