"""Thermostats, fans, media players and scenes, and the limits the gateway holds them to (decision #87)."""
import json
import re
import unittest

from novak_gateway.auth import Identity
import test_house
from test_house import FakeHA

HEAT_COOL = ["off", "heat", "cool", "heat_cool"]
SPEAKER = 1 | 4 | 8 | 16 | 32 | 128 | 256 | 1024 | 4096 | 16384


def climate(eid, name, state, area, temp=None, low=None, high=None, now=70, modes=HEAT_COOL):
    return [eid, name, state, area, None, temp, low, high, now, modes, 45, 92]


def player(eid, name, state, area=None, volume=0.3, features=SPEAKER):
    return [eid, name, state, area, None, volume, features, "A Song"]


class Home(FakeHA):
    """Answers each domain's lookup, and applies thermostat calls so they can be read back."""

    def __init__(self):
        super().__init__()
        self.lag = False
        self.rows_for = {
            "climate": [climate("climate.l1", "Thermostat L1", "heat_cool", "L1 Kitchen", low=65, high=72),
                        climate("climate.l2", "Thermostat L2", "heat", "L2 Kitchen", temp=71),
                        climate("climate.l3", "Thermostat L3", "heat_cool", "L3 Hallway", low=64, high=73),
                        climate("climate.car", "Car", "off", None, temp=72)],
            "fan": [["fan.bath", "Bath Fan", "off", "L3 Bathroom", None, None],
                    ["fan.tower", "Tower Fan", "unavailable", None, None, None]],
            "media_player": [player("media_player.a", "[L2] Living Room", "playing"),
                             player("media_player.a2", "[L2] Living Room", "playing", "L2 Living Room", None),
                             player("media_player.b", "Currents", "paused"),
                             player("media_player.gone", "Mars", "unavailable"),
                             player("media_player.kid", "Child's TV", "playing")],
            "scene": [["scene.movie", "Movie", "x", None, None, ["light.a", "media_player.b"]],
                      ["scene.leave", "Leave", "x", None, None, ["light.a", "lock.front"]],
                      ["scene.hue", "Relax", "x", None, None, None]],
        }

    def template(self, template):
        m = re.search(r"in states\.(\w+) ", template)
        return json.dumps(self.rows_for[m.group(1)]) if m else super().template(template)

    def call_service(self, domain, service, entity_id, data=None):
        super().call_service(domain, service, entity_id, data)
        if domain != "climate" or self.lag:
            return
        row = next(r for r in self.rows_for["climate"] if r[0] == entity_id)
        if service == "set_hvac_mode":
            row[2] = data["hvac_mode"]
        for key, i in (("temperature", 5), ("target_temp_low", 6), ("target_temp_high", 7)):
            if key in (data or {}):
                row[i] = data[key]


class DeviceTests(unittest.TestCase):
    call = test_house.HouseTests.call

    def setUp(self):
        test_house.HouseTests.setUp(self)
        self.ha = Home()
        self.gw.house.sleep = lambda s: None
        self.config = self.gw.dir.settings["house"]
        self.config.update(climate={"entities": ["climate.l?"]}, exclude=["media_player.kid"])
        self.asked, self.verdict = [], "approved"
        self.gw._confirm = lambda identity, entry, tool, args, title=None, summary=None: (
            self.asked.append((entry.name, summary)) or self.verdict)

    def refused(self, tool, args, said):
        text, err = self.call(tool, args)
        self.assertTrue(err, text)
        self.assertIn(said, text)
        self.assertEqual(self.ha.calls, [], text)

    # which thermostats ------------------------------------------------------------------------
    def test_only_listed_thermostats_are_seen_or_changed(self):
        text, _ = self.call("house_state", {"what": "climate"})
        self.assertIn("Thermostat L1: heat_cool, holds 65 to 72, now 70", text)
        self.assertIn("Thermostat L2: heat, set to 71", text)
        self.assertNotIn("Car", text)
        self.refused("climate_set", {"where": "Car", "mode": "heat"}, "no thermostat matches")

    def test_with_none_listed_there_are_none(self):
        del self.config["climate"]
        self.refused("climate_set", {"where": "all", "temperature": 70}, "no thermostats are set up")

    # all three ----------------------------------------------------------------------------------
    def test_all_three_warmer_shifts_each_ones_own_setting_and_is_read_back(self):
        text, err = self.call("climate_set", {"where": "all", "change_by": 2})
        self.assertFalse(err, text)
        self.assertEqual([c.get("data") for c in self.ha.calls],
                         [{"target_temp_low": 67, "target_temp_high": 74}, {"temperature": 73},
                          {"target_temp_low": 66, "target_temp_high": 75}])
        self.assertEqual(text.count("Confirmed"), 3)

    def test_a_range_for_all_with_the_mode_that_takes_it(self):
        text, err = self.call("climate_set", {"where": "L1, L2, L3", "mode": "heat_cool", "low": 66, "high": 73})
        self.assertFalse(err, text)
        self.assertEqual(text.count("Confirmed"), 3)

    def test_one_temperature_for_a_range_changes_nothing_at_all(self):
        self.refused("climate_set", {"where": "all", "temperature": 70}, "ask for the low and high")

    def test_outside_the_limits_is_refused_not_rounded(self):
        for args in ({"where": "L2", "temperature": 95}, {"where": "L2", "temperature": 55},
                     {"where": "L2", "change_by": 15}, {"where": "L1", "low": 50}):
            self.refused("climate_set", args, "outside the allowed 60 to 80")

    def test_limits_can_be_changed_but_never_past_the_thermostats_own(self):
        self.config["climate"]["max"] = 120
        self.refused("climate_set", {"where": "L2", "temperature": 95}, "60 to 92")

    def test_one_unknown_name_changes_none(self):
        self.refused("climate_set", {"where": "L2, attic", "temperature": 70}, "attic")

    def test_a_change_that_does_not_show_is_not_called_done(self):
        self.ha.lag = True
        text, err = self.call("climate_set", {"where": "L2", "temperature": 68})
        self.assertTrue(err)
        self.assertIn("NOT CONFIRMED", text)
        self.assertNotIn("Confirmed T", text)

    def test_a_silent_thermostat_is_reported(self):
        self.ha.rows_for["climate"][0][2] = "unavailable"
        text, err = self.call("climate_set", {"where": "L1, L2", "mode": "heat", "temperature": 68})
        self.assertTrue(err)
        self.assertIn("not responding: Thermostat L1", text)
        self.assertIn("Confirmed Thermostat L2", text)

    def test_off_needs_a_yes(self):
        self.verdict = "denied"
        self.refused("climate_set", {"where": "all", "mode": "off"}, "declined")
        self.assertEqual(self.asked, [("house", "Turn off: Thermostat L1, Thermostat L2, Thermostat L3")])
        self.verdict = "approved"
        self.assertFalse(self.call("climate_set", {"where": "L2", "mode": "off"})[1])

    def test_changing_temperature_asks_nobody(self):
        self.call("climate_set", {"where": "L2", "temperature": 69})
        self.assertEqual(self.asked, [])

    # fans and media ----------------------------------------------------------------------------
    def test_a_fan_is_set_and_a_dead_one_is_named(self):
        text, err = self.call("fan_set", {"where": "all", "state": "on", "percentage": 50})
        self.assertFalse(err, text)
        self.assertEqual(self.ha.calls, [{"domain": "fan", "service": "turn_on", "entity_id": "fan.bath",
                                          "data": {"percentage": 50}}])
        self.assertIn("Not responding: Tower Fan", text)

    def test_one_speaker_listed_twice_gets_one_command_and_hidden_players_none(self):
        self.call("media_set", {"where": "all", "action": "pause"})
        self.assertEqual([c["entity_id"] for c in self.ha.calls], ["media_player.a"])

    def test_only_pause_and_stop_go_everywhere_and_volume_has_a_ceiling(self):
        self.refused("media_set", {"where": "all", "action": "volume", "volume_pct": 40}, "only pause and stop")
        self.refused("media_set", {"where": "currents", "action": "volume", "volume_pct": 95}, "above the allowed 80%")
        self.refused("media_set", {"where": "mars", "action": "play"}, "none responding")

    def test_volume(self):
        self.call("media_set", {"where": "currents", "action": "volume", "volume_pct": 40})
        self.assertEqual(self.ha.calls[0]["data"], {"volume_level": 0.4})

    # scenes -------------------------------------------------------------------------------------
    def test_a_scene_of_lights_and_players_just_runs(self):
        self.assertFalse(self.call("scene_run", {"name": "movie"})[1])
        self.assertEqual(self.asked, [])

    def test_a_scene_with_a_lock_or_unknown_contents_needs_a_yes(self):
        self.verdict = "expired"
        for name in ("Leave", "Relax"):
            self.refused("scene_run", {"name": name}, "not run")
        self.assertEqual(len(self.asked), 2)
        self.assertIn("lock", self.asked[0][1])

    def test_no_scenes(self):
        self.ha.rows_for["scene"] = []
        self.refused("scene_run", {"name": "movie"}, "no scenes")

    # who ------------------------------------------------------------------------------------------
    def test_a_mail_connection_cannot_use_any_of_them(self):
        mail = Identity("person", "tmeuze", "key", self.me.person, scope=("mail", "house"))
        self.assertEqual([t["name"] for t in self.gw.list_tools(mail) if t["name"].startswith("house__")],
                         ["house__house_state"])
        for tool in ("climate_set", "fan_set", "media_set", "scene_run"):
            self.assertTrue(self.call(tool, {"where": "all"}, who=mail)[1])
        self.assertEqual(self.ha.calls, [])


if __name__ == "__main__":
    unittest.main()
