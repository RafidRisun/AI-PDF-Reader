import json
import logging
from base64 import b64decode

from langchain_core.prompt_values import PromptValue
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import SecretStr

from .answer import AnswerDraft, AnswerProviderError, AnswerUnavailableError

logger = logging.getLogger(__name__)


def gemini_generator(
    api_key: SecretStr, *, model: str = "gemini-3.1-flash-lite",
) -> Runnable[PromptValue, object]:
    """Build a LangChain generator backed by the Gemini Developer API."""
    import httpx2
    from google import genai
    from google.genai import errors, types

    transient_codes = [408, 429, 500, 502, 503, 504]
    client = genai.Client(
        api_key=api_key.get_secret_value(),
        vertexai=False,
        http_options=types.HttpOptions(
            timeout=30_000,
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )

    def generate(prompt: PromptValue) -> object:
        system, user = prompt.to_messages()
        contents = user.content
        if isinstance(contents, list):
            text, image = contents
            contents = [text["text"], types.Part.from_bytes(
                data=b64decode(image["base64"]), mime_type=image["mime_type"],
            )]
        try:
            response = client.models.generate_content(
                model=model,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=system.content,
                    response_mime_type="application/json",
                    response_json_schema=AnswerDraft.model_json_schema(),
                    temperature=0,
                    max_output_tokens=2048,
                ),
            )
        except errors.APIError as error:
            if error.code in transient_codes:
                logger.warning("Gemini answer request failed with upstream HTTP %s", error.code)
                raise AnswerUnavailableError("Gemini is temporarily unavailable.") from None
            raise AnswerProviderError("Gemini rejected the answer request.") from None
        except (httpx2.TransportError, TimeoutError):
            raise AnswerUnavailableError("Could not reach Gemini.") from None

        if not response.candidates or response.candidates[0].finish_reason != types.FinishReason.STOP:
            raise AnswerProviderError("Gemini returned an incomplete answer.")
        try:
            return json.loads(response.text or "")
        except ValueError:
            raise AnswerProviderError("Gemini returned an invalid JSON answer.") from None

    return RunnableLambda(generate)
