"""The layers of a file's reading (``triage/READING-FORMAT.md``), made beside its text by the one reader (extract_text).

``media_facts``  what the file itself says: time, place, device, each with its source
``ocr_lines``    printed lines with their boxes, and the values in them
``scenes``       where a video's picture changes, and the frames to read
``look``         what the image model sees: a description, objects and people with boxes
``people``       the people of separate frames joined into numbered tracks
``events``       what happens, put together by the text model from the other layers, each event citing its items
``assemble``     the reading itself, the flat text, and where each item's words are in that text

The reading is kept in ``ExtractedDocument.metadata["reading"]``.
"""
KEY = "reading"
