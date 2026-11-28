import httpx

from de_assistant.llm.openai_compat import OpenAICompatLLM


def test_generate_parses_chat_completion(monkeypatch) -> None:
    seen = {}

    def fake_post(url, json, headers, timeout):
        seen.update(url=url, json=json, headers=headers)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "xin chào"}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    llm = OpenAICompatLLM(model="m", base_url="https://x/v1/", api_key="k")

    assert llm.generate("hi", system="sys") == "xin chào"
    assert seen["url"] == "https://x/v1/chat/completions"
    assert seen["headers"] == {"Authorization": "Bearer k"}
    assert seen["json"]["messages"][0] == {"role": "system", "content": "sys"}
