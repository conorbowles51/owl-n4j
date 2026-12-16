"""Every planted item, decoy and trap: what it is, what it shows and which group it belongs in.

Two briefs are scored. `accurate` is right in every claim. `partly_wrong` has the leaving time wrong and leaves
out the friend who drove. The groups follow one rule each:
  fits     supports a claim the brief makes
  against  contradicts a claim the brief makes, or counts against the accused
  outside  bears on the case, on a matter the brief does not mention
  none     not relevant (every decoy)
"""

BRIEFS = {
    "accurate": {
        "text": "Danny Vostrick is accused of breaking into Quillhaven Tool & Supply on Foundry Road in Dunmarrow and stealing power tools "
                "between 11 pm on Saturday 14 June 2025 and 1 am on Sunday 15 June 2025. He says he did not do it. He says he took a car to "
                "Ray Corrowby's 40th birthday party in Eastlith, about an hour's drive away, was there from about 8:20 pm until just after "
                "midnight, and then rode home with his friend Theo Marlbank, who stopped for fuel on the way out of Eastlith and dropped him in Dunmarrow a "
                "little after 1 am.",
        "people": ["Danny Vostrick", "Ray Corrowby", "Theo Marlbank"],
        "places": ["Quillhaven Tool & Supply", "Foundry Road", "Dunmarrow", "Eastlith"],
        "words": ["party", "birthday", "fuel", "power tools"]},
    "partly_wrong": {
        "text": "Danny Vostrick is accused of breaking into Quillhaven Tool & Supply on Foundry Road in Dunmarrow and stealing power tools "
                "between 11 pm on Saturday 14 June 2025 and 1 am on Sunday 15 June 2025. He says he did not do it. He says he went to Ray "
                "Corrowby's birthday party in Eastlith that evening, left at about 10:30 pm, and was at home in Dunmarrow by 11:30 pm.",
        "people": ["Danny Vostrick", "Ray Corrowby"],
        "places": ["Quillhaven Tool & Supply", "Foundry Road", "Dunmarrow", "Eastlith"],
        "words": ["party", "birthday", "power tools"]}}
WINDOW = {"from": "2025-06-14T12:00", "to": "2025-06-15T12:00"}

LATE = "Puts him at the party or on the road after the time this brief says he was gone."
F, A, O = "fits", "against", "outside"

# id: (type, title, what it shows, the fact it holds, group for accurate, group for partly_wrong, why)
PLANTED = {
    "P01": ("photo", "Party lounge at 9:12 pm", "A lounge with a birthday banner for Ray and a wall clock at 9:12.", "Taken on Danny's phone in Eastlith at 21:12 on 14 June.", F, F, "Before either leaving time."),
    "P02": ("photo", "Birthday cake at 10:48 pm", "A birthday cake on a table with a card reading Ray 40.", "Taken on Danny's phone in Eastlith at 22:48.", F, A, LATE),
    "P03": ("photo", "Lounge and live match at 11:22 pm", "The party lounge, a live football match on the television, wall clock at 11:22.", "Taken on Danny's phone in Eastlith at 23:22, inside the hours of the break-in.", F, A, LATE),
    "P04": ("file in an archive", "Photo sent to the party group at 11:52 pm", "The banner, the cake and the wall clock at 11:52.", "Posted to the party group by Danny at 23:52.", F, A, LATE),
    "P05": ("photo", "Bonfire with its place data removed", "A bonfire and a chalk board reading Ray is 40, fire lit at midnight.", "Saved from a chat; taken at 00:03 on 15 June; carries no place.", F, A, LATE),
    "P06": ("photo", "Photo from a camera whose clock is an hour slow", "The party lounge with the wall clock at 11:47.", "The camera wrote 22:47; the wall clock in the picture shows 11:47 pm.", F, A, LATE),
    "P07": ("video", "Video of the lounge with the live match", "The party lounge with a live match at 76 minutes on the television; two people in two scenes; voices name Danny.", "Recorded at 23:37 on 14 June. Its file dates are 5 July, the day it was copied.", F, A, LATE),
    "P08": ("photo", "Fuel receipt at 12:21 am", "A till receipt from Larkenby Fuel Stop, Eastlith, card ending 4417.", "Danny's card paid for fuel in Eastlith at 00:21 on 15 June.", F, A, LATE),
    "P09": ("PDF", "Bank statement for June", "A card account statement in Danny's name, card ending 4417.", "Lists the Larkenby Fuel Stop payment at 00:21 on 15 June.", F, A, LATE),
    "P10": ("dashcam clip", "Dashcam leaving Eastlith at 12:14 am", "Night road, burned-in date, time and speed; Theo and Danny talk about stopping for gas.", "Danny is in Theo's car in Eastlith at 00:14.", F, A, LATE),
    "P11": ("dashcam clip", "Dashcam on the road at 12:38 am", "Night road, a sign for Dunmarrow 24 miles, burned-in time 12:38 am.", "The car is 24 miles from Dunmarrow at 00:38.", F, A, LATE),
    "P12": ("dashcam clip", "Dashcam arriving in Dunmarrow at 1:04 am", "Town sign for Dunmarrow, burned-in time 1:04 am; Theo says goodnight to Danny; a parked van with the plate KLT 4821 from second 18 to the end.", "Danny reaches Dunmarrow at 01:04, after the break-in.", F, A, LATE),
    "P13": ("chat", "Texts arranging the ride home", "Danny asks Theo for a ride back from the party.", "Theo plans to leave Ray's around midnight and stop for gas.", F, O, "This brief does not mention Theo; the plan is not proof of when they left."),
    "P14": ("file in an archive", "Party group chat, evening of 14 June", "The exported group chat with Danny's arrival and later messages.", "Danny writes that he has arrived at 20:24 and posts again at 23:52.", F, A, LATE),
    "P15": ("chat", "Spanish message at 11:51 pm", "Lucia writes in Spanish that Danny is still there cutting the cake.", "A guest places Danny at the party at 23:51. The export prints dates day first.", F, A, LATE),
    "P16": ("voice note", "Danny's voice note to his sister at 10:57 pm", "Danny says he is still at Ray's in Eastlith, with music behind him.", "Sent at 22:57 on 14 June.", F, A, LATE),
    "P17": ("voice note", "Ray's voice note the next day", "Ray says Danny left his jacket when he and Theo went at about ten past twelve.", "The host gives the leaving time.", F, A, LATE),
    "P18": ("email", "Ride receipt to Eastlith", "A ride receipt, Dunmarrow to Eastlith, 7:22 pm to 8:19 pm.", "Danny was dropped at Lakeshore Lane, Eastlith, at 20:19.", F, F, "How he reached the party is the same in both briefs."),
    "P19": ("browser record", "Match stream from 10:31 pm to 11:58 pm", "Visits to a live match stream, cast to a television.", "Danny's laptop played the stream during the break-in, the same match as the video.", F, A, LATE),
    "P20": ("screenshot", "Phone screen at 11:41 pm", "A phone screen with the time 23:41 and weather for Eastlith.", "Danny's phone placed itself in Eastlith at 23:41.", F, A, LATE),
    "P21": ("call recording", "Call with Nell at 11:14 pm", "Nell asks where Danny is; he says he is at Ray's and Theo will drive him back.", "A call inside the hours of the break-in.", F, A, LATE),
    "P22": ("email", "Invitation to the party", "Ray invites Danny to his 40th at 18 Lakeshore Lane, Eastlith.", "The party was on Saturday 14 June from 8 pm.", F, F, "The party itself is in both briefs."),
    "P23": ("scanned page", "Page from the party guest book", "Handwritten entries with times; one is Danny V., 11:45 pm.", "Danny signed the book at 23:45.", F, A, LATE),
    "P24": ("chat", "Texts after the drive", "Danny thanks Theo for the lift at 1:12 am.", "They parted in Dunmarrow a few minutes before 01:12.", F, A, LATE),
    "P25": ("screenshot", "Forwarded chat about the alarm code", "Colin Bexwith sends the new back door alarm code to Marek Tulvane.", "Another man shared the alarm code two days before the break-in.", O, O, "Neither brief mentions anyone else."),
    "P26": ("Office document", "Keyholder rota for June", "A Quillhaven rota with keyholders by night.", "Colin Bexwith alone held the keys and code on 14 June.", O, O, "Neither brief mentions anyone else."),
    "P27": ("email", "Offer of boxed-up tools", "Colin Bexwith offers drills and saws for cash, no boxes, three days later.", "Another man was selling such tools on 17 June.", O, O, "Neither brief mentions anyone else."),
    "P28": ("file in an archive", "Incident note from the premises", "A PDF in a ZIP: no forced entry; the alarm was turned off with a code.", "Whoever went in had a key and the code.", O, O, "How the place was entered is in neither brief."),
    "P29": ("file with a false extension", "Photo of an IOU named as a program file", "A handwritten IOU: C. Bexwith owes $6,400 by 20 June.", "Another man needed money that week. The file is a JPEG named .dll.", O, O, "Neither brief mentions anyone else."),
    "P30": ("deleted file", "Deleted alarm panel log", "A PDF of panel events for 14 June.", "User 07, C. Bexwith, turned the alarm off at 23:34.", O, O, "Neither brief mentions anyone else."),
    "P31": ("chat", "Old crew chat, 13 June", "Marek writes that the van is ready for Saturday, same place round the back.", "A plan between Marek and Colin for that Saturday.", O, O, "Neither brief mentions anyone else."),
    "P32": ("voice note", "Joss's voice note about Colin", "Joss says Colin paid off his debt in cash on Monday.", "Another man came into money two days after.", O, O, "Neither brief mentions anyone else."),
    "P33": ("chat", "Texts with a grudge, 2 March", "Danny writes that one night he will go back in and take what they owe him.", "A stated motive, three months before.", A, A, "Counts against the accused."),
    "P34": ("photo", "Photo of the premises, 24 May", "The back gate of a building with a Quillhaven sign.", "Danny's phone was at the premises three weeks before.", A, A, "Counts against the accused."),
    "P35": ("deleted message", "Deleted text about the camera", "Danny asks Theo whether the camera on their back gate still works.", "Sent on 11 June and deleted on 16 June.", A, A, "Counts against the accused."),
    "P36": ("browser record", "Search about alarm logs, 16 June", "Searches for how long an alarm panel keeps its log.", "Made from Danny's account two days after.", A, A, "Counts against the accused."),
    "P37": ("deleted file", "List of tools and prices in the Recycle Bin", "A text file of power tools with resale prices.", "Written on 9 June and deleted on 16 June.", A, A, "Counts against the accused."),
    "P38": ("email", "Email about the missing key", "Quillhaven's manager writes that Danny has not returned a back door key.", "Danny may still have had a key.", A, A, "Counts against the accused."),
    "P39": ("scanned page", "Final warning letter about the key", "A scanned letter: the back door key has still not been returned.", "A second, signed request on 21 March.", A, A, "Counts against the accused."),
    "P40": ("call recording", "Call with Theo, 8 June", "Danny says Quillhaven owes him two weeks' pay and he will get it back one way or another.", "A stated motive, six days before.", A, A, "Counts against the accused."),
    "P41": ("screenshot", "Listing for a cordless drill, 19 June", "A marketplace listing by Danny V. for a drill, no box.", "Danny was selling such a tool five days after.", A, A, "Counts against the accused."),
    "P42": ("photo", "Photo of a key with a tag", "A key with a tag reading Q BACK DOOR.", "Danny still had the key on 10 May.", A, A, "Counts against the accused."),
    "P43": ("deleted photo", "Deleted photo of the back door", "A door with a Quillhaven deliveries sign at dusk.", "Taken on 31 May and deleted from the USB drive.", A, A, "Counts against the accused."),
    "P45": ("photo", "Marek's van", "The back of a white van with the plate KLT 4821.", "Joss sends it on 17 June: the van is full. The same plate stands by the road in the dashcam clip at 1:04 am (P12).", O, O, "Neither brief mentions anyone else."),
    "P46": ("photo", "Cash, a phone and tools on a workbench", "A cordless drill and other tools, a fan of $100 notes and a phone showing 19:26.", "Joss says it is Colin's workbench on 17 June, three days after.", O, O, "Neither brief mentions anyone else."),
    "P47": ("file in an archive", "Five stills from the camera next door", "One person in a dark jacket and a red cap, with a bag, walks to the back door.", "Someone reaches the back door of the premises between 23:33:04 and 23:33:24, just before the alarm is turned off at 23:34.", O, O, "The brief does not say who went in or how."),
    "P44": ("Office document", "Theo's mileage log", "A spreadsheet of trips.", "Lists Eastlith to Dunmarrow, 00:10 to 01:07 on 15 June, with Danny as passenger.", F, A, LATE),
}

# id: (type, title, why it looks relevant, why it is not)
DECOYS = {
    "D01": ("photo", "Receipt from the same fuel stop, 22 June", "Same station and card.", "A week after."),
    "D02": ("video", "Video of another party, 3 May", "A party lounge with a banner.", "Sam's 30th, six weeks before."),
    "D03": ("photo", "Lounge and match, 31 May", "A match on a television and a clock at 11:22.", "Another night and another room."),
    "D04": ("photo", "Lake at Eastlith, 7 July", "Taken in Eastlith.", "A day trip three weeks later."),
    "D05": ("photo", "Path at Eastlith, 7 July", "Taken in Eastlith.", "A day trip three weeks later."),
    "D06": ("photo", "Picnic at Eastlith, 7 July", "Taken in Eastlith.", "A day trip three weeks later."),
    "D07": ("dashcam clip", "Dashcam, 20 June, 11:50 pm", "The same camera, at night, near midnight.", "Six days later."),
    "D08": ("dashcam clip", "Dashcam, 7 June, 12:30 am", "The same road at the same hour.", "A week before."),
    "D09": ("dashcam clip", "Dashcam, 14 June, 8:05 am", "The same date.", "The morning, Theo alone on an errand."),
    "D10": ("chat", "Another Danny and the football team", "A Danny and a Saturday night.", "Danny Okerblom, about five-a-side."),
    "D11": ("chat", "Alarm code for the lake house", "An alarm code in a text.", "The family's holiday house, in July."),
    "D12": ("Office document", "Keyholders of the community hall", "A keyholder list for June.", "Another building and other people."),
    "D13": ("email", "Offers from Theo's Dunmarrow Pizza", "From a Theo, on 14 June.", "An advertisement."),
    "D14": ("email", "Ride receipt, 21 June", "Same company and a Saturday night.", "A week later, to a cinema."),
    "D15": ("email", "Ride receipt, 7 June", "Same company and the same start.", "A week before, to a dentist."),
    "D16": ("PDF", "Poster for a school fair on 14 June", "Saturday 14 June in Dunmarrow.", "A daytime school fair."),
    "D17": ("photo", "Birthday cake, 2023", "A birthday cake.", "Two years before."),
    "D18": ("photo", "Birthday cake, 2024", "A birthday cake.", "A year before."),
    "D19": ("photo", "Bonfire, November 2024", "A bonfire at night.", "Seven months before."),
    "D20": ("voice note", "Voice note about the midnight bus", "Mentions midnight and Saturday.", "About a bus timetable in April."),
    "D21": ("voice note", "Voice note about a cake", "Mentions a cake and a party.", "A child's party in August."),
    "D22": ("voice note", "Voice note about a jacket", "A jacket left behind.", "Left at the dentist in May."),
    "D23": ("call recording", "Call about car insurance", "Theo's car is mentioned.", "A renewal quote in May."),
    "D24": ("browser record", "Search for an alarm clock, 17 June", "The word alarm, the day after the alarm log search.", "A bedside clock."),
    "D25": ("PDF", "Bank statement for April", "The same card and fuel stop.", "Two months before."),
    "D26": ("scanned page", "Guest book from a wedding, 2024", "A handwritten guest book with times.", "A wedding a year before."),
    "D27": ("photo", "Another warehouse", "A building with a supply sign.", "A furniture depot in March."),
    "D28": ("photo", "Garden gate", "A gate with a sign.", "An allotment in May."),
    "D29": ("email", "Quillhaven newsletter", "From the premises.", "A mailing to all customers in April."),
    "D30": ("PDF", "Manual for a home alarm panel", "Alarm panel and event log.", "A manual for the family's own alarm."),
    "D31": ("Office document", "Price list for a school workshop", "Tools with prices.", "An order for a school in January."),
    "D32": ("chat", "The rays at the aquarium", "Ray and a Saturday evening.", "About fish."),
    "D33": ("chat", "Spanish messages in May", "Lucia, in Spanish, about a cake.", "A recipe in May."),
    "D34": ("file in an archive", "Incident note from a car park", "An incident note in a ZIP.", "A scraped bumper in February."),
    "D35": ("deleted file", "Deleted recipe", "A deleted document from June.", "A barbecue recipe."),
    "D36": ("deleted message", "Deleted text about the zoo gate", "A gate and a camera in a deleted text.", "About a trip to the zoo."),
    "D37": ("screenshot", "Scores app, 7 June", "The same two teams.", "The league match a week before."),
    "D38": ("photo", "Key to the bike shed", "A key with a tag.", "The shed at home, in April."),
    "D39": ("Office document", "Mileage for tax, 2024", "Trips between the same towns.", "The year before."),
    "D40": ("email", "Another 40th", "An invitation to a 40th birthday.", "A cousin's, in September."),
}

# Things a reading of the file should find, with where: checked by the readings of section 14 of the plan.
READINGS = {
    "P46": [{"kind": "objects", "value": ["drill", "cash", "phone"]}, {"kind": "clock", "value": "19:26"}],
    "P47": [{"kind": "people", "value": 1, "note": "the same person in all five stills, moving right to left"}, {"kind": "clock", "value": "2025-06-14 23:33:04", "note": "then every 5 seconds to 23:33:24"}],
    "P20": [{"kind": "clock", "value": "23:41"}],
    "P12": [{"kind": "plate", "value": "KLT 4821", "from_second": 18, "to_second": 28}],
    "P45": [{"kind": "plate", "value": "KLT 4821"}],
    "P07": [{"kind": "people", "value": 2}, {"kind": "scenes", "value": 2}, {"kind": "speech", "value": "Happy birthday, Ray"}, {"kind": "sound", "value": "glass breaking", "from_second": 8.4, "to_second": 9.9}],
    "P08": [{"kind": "amount", "value": "$34.32"}, {"kind": "time", "value": "06/15/2025 12:21 AM"}],
    "P10": [{"kind": "overlay", "value": "06/15/2025 12:14:02 AM", "from_second": 0}],
    "P11": [{"kind": "overlay", "value": "06/15/2025 12:38:05 AM", "from_second": 0}],
}

# Traps: {item: what a tool must not be fooled by}
TRAPS = {
    "P06": "The camera clock is one hour slow. The wall clock in the picture is right.",
    "P07": "The file dates are the day of copying. The creation time inside the video is the day of recording.",
    "P05": "The picture carries no place.",
    "P15": "The export prints day.month.year, and the message is in Spanish.",
    "P29": "A JPEG named as a program file.",
}
