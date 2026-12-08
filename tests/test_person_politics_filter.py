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


def test_units_and_extremist_parties_are_blocked_everywhere():
    for title in ("2ND INFANTRY DIVISION", "Zomerfeest in het kleuterhuis van de NSB Summer party",
                  "TET CELEBRATION (NEW YEAR)", "Photo Op Week 1-7 October 1990 Tape #3"):
        assert nara._blocked_title(title), title
        assert nara._blocked_title(title, ["persons"]), title
    assert not nara._blocked_title("Drukte aan het strand")


def test_wwii_pacific_and_civic_action_titles_are_blocked():
    from carlecool import nara
    for title in ("Iwo beach scenes, OS2U landing, landing craft on water", "MICRONESIA CIVIC ACTION"):
        assert nara._blocked_title(title), title


def test_elections_and_pacts_are_blocked_even_with_persons():
    from carlecool import nara
    persons = ("kennedy", "jfk", "onassis", "president", "white house")
    for title in ("Presidential Nominations, USA", "LAOS NEUTRALITY PACT; ETC", "Kennedy Campaign Rally"):
        assert nara._blocked_title(title, persons), title


def test_warships_presidential_trips_and_vietnam_roads_8_dec():
    from carlecool import nara
    for title in ("FIRST POSTWAR AIRCRAFT CARRIER IS LAUNCHED [ETC.]", "PAVING OF HIGHWAY QL14",
                  "Exchange with Reporters En Route to the Opening Day",
                  "Trip to Kennebunkport: Saint Anne's Church; Golf"):
        assert nara._blocked_title(title), title
    assert not nara._blocked_title("Baseball game at night")
