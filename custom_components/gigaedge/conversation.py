"""Russian single-turn smart-home conversation agent."""
from homeassistant.components import conversation
from homeassistant.helpers import intent

from .client import request


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([GigaEdgeAgent(entry)])


class GigaEdgeAgent(conversation.ConversationEntity):
    _attr_name = "Гига Ёж"
    _attr_supported_features = conversation.ConversationEntityFeature.CONTROL

    def __init__(self, entry):
        self._entry = entry
        self._attr_unique_id = entry.entry_id

    @property
    def supported_languages(self):
        return ["ru"]

    async def _async_handle_message(self, user_input, chat_log):
        result = intent.IntentResponse(language=user_input.language)
        try:
            answer = await request(self._entry.data, user_input.text)
        except (OSError, EOFError, TimeoutError, ValueError):
            result.async_set_error(intent.IntentResponseErrorCode.UNKNOWN,
                                   "Не удалось подтвердить выполнение команды. Проверьте состояние устройства.")
        else:
            chat_log.async_add_assistant_content_without_tools(
                conversation.AssistantContent(agent_id=user_input.agent_id, content=answer)
            )
            result.async_set_speech(answer)
        return conversation.ConversationResult(response=result, conversation_id=chat_log.conversation_id)
