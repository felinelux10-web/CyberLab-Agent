

def test_agent_tracks_one_completed_turn_without_reinterpreting_result():
    from types import SimpleNamespace

    from lab_v4_dev.core.agent import Agent

    agent = object.__new__(Agent)
    agent.loop = object()
    agent.state = SimpleNamespace(mode="normal")
    agent.conv_manager = SimpleNamespace(
        process=lambda text: {"status": "success", "text": f"echo:{text}"}
    )
    agent.dialogue_memory = None
    agent.memory = None
    agent.context = None
    agent.session = None

    result = agent.run("hello")

    assert result == {"status": "success", "text": "echo:hello"}
    assert agent._last_turn_lifecycle.phase == "completed"
    assert agent._last_turn_lifecycle.iteration == 0
