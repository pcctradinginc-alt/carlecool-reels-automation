from carlecool import nara


def test_unlocked_persons_still_skip_troops_summits_and_diplomacy():
    allow = ["persons"]
    for title in ("King George VI and Queen Elizabeth review troops, 1939",
                  "Trip to Japan. (Tokyo Summit) Arrival of the Heads of State",
                  "Bezoek ambassadeur aan koningin",
                  "Prime Minister meets the President"):
        assert nara._blocked_title(title, allow), title
    for title in ("President and Mrs. Kennedy sailing off Hyannis Port",
                  "Trip to California. Arrival at Los Angeles airport",
                  "Jacqueline Kennedy Onassis at Skorpios"):
        assert not nara._blocked_title(title, allow), title
