"""The layers of a file's reading (``triage/READING-FORMAT.md``), made beside its text by the one reader (extract_text).

``media_facts``  what the file itself says: time, place, device and signs of editing, each with its source
``specialists``  the picture and sound readers of the vision service: print, objects, plates, people, sounds, image search
``ocr_lines``    printed lines joined and followed over time, and Tesseract where the vision service is not set up
``scenes``       where a video's picture changes, and the stills to read
``look``         what the image model says is shown, and its second look at print the text reader was unsure of
``events``       what happens, put together by the text model from the other layers, each event citing its items
``checks``       where two readers disagree, said for a person
``assemble``     the reading itself, the flat text, and where each item's words are in that text
``places``       the seconds and boxes carried on to chunks, claims and entities

The reading is kept in ``ExtractedDocument.metadata["reading"]``.
"""
KEY = "reading"
