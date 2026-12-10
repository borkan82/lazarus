       IDENTIFICATION DIVISION.
       PROGRAM-ID. STOCK.
      *----------------------------------------------------------------
      * Stock movements, sorted by item code. Prints one line per item
      * (a control break on the item code) with the quantities
      * received, issued and adjusted and the stock on hand; an item
      * with less than zero on hand is flagged SHORT. A movement of an
      * unknown type is printed as REJECTED and not counted. Ends with
      * a line of totals. Reads movements until END.
      *
      * Input record (11 chars):
      *   1-6   item code
      *   7     type: R receipt, I issue, A adjustment (signed)
      *   8-11  quantity, S9(3) with a leading separate sign, e.g. -005
      *----------------------------------------------------------------
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-IN-REC.
           05  IN-ITEM             PIC X(6).
           05  IN-TYPE             PIC X.
           05  IN-QTY              PIC S9(3)
                                   SIGN IS LEADING SEPARATE CHARACTER.
       01  WS-EOF                  PIC X       VALUE 'N'.
           88  END-OF-INPUT                    VALUE 'Y'.
       01  WS-PREV-ITEM            PIC X(6)    VALUE SPACES.
       01  WS-RECEIVED             PIC S9(4)   VALUE ZERO.
       01  WS-ISSUED               PIC S9(4)   VALUE ZERO.
       01  WS-ADJUSTED             PIC S9(4)   VALUE ZERO.
       01  WS-ON-HAND              PIC S9(4)   VALUE ZERO.
       01  WS-ITEMS                PIC 9(3)    VALUE ZERO.
       01  WS-SHORT                PIC 9(3)    VALUE ZERO.
       01  WS-REJECTED             PIC 9(3)    VALUE ZERO.
       01  WS-ITEM-LINE.
           05  OUT-ITEM            PIC X(6).
           05  FILLER              PIC X(2)    VALUE SPACES.
           05  OUT-RECEIVED        PIC Z,ZZ9.
           05  FILLER              PIC X       VALUE SPACE.
           05  OUT-ISSUED          PIC Z,ZZ9.
           05  FILLER              PIC X       VALUE SPACE.
           05  OUT-ADJUSTED        PIC -Z,ZZ9.
           05  FILLER              PIC X       VALUE SPACE.
           05  OUT-ON-HAND         PIC -Z,ZZ9.
           05  FILLER              PIC X       VALUE SPACE.
           05  OUT-FLAG            PIC X(5).
       01  WS-REJECT-LINE.
           05  FILLER              PIC X(9)    VALUE 'REJECTED '.
           05  REJ-REC             PIC X(11).
       01  WS-TOTAL-LINE.
           05  FILLER              PIC X(7)    VALUE 'ITEMS: '.
           05  TOT-ITEMS           PIC ZZ9.
           05  FILLER              PIC X(9)    VALUE '  SHORT: '.
           05  TOT-SHORT           PIC ZZ9.
           05  FILLER              PIC X(12)   VALUE '  REJECTED: '.
           05  TOT-REJECTED        PIC ZZ9.

       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM READ-MOVE
           PERFORM UNTIL END-OF-INPUT
               IF IN-ITEM NOT = WS-PREV-ITEM
                   IF WS-PREV-ITEM NOT = SPACES
                       PERFORM PRINT-ITEM
                   END-IF
                   PERFORM START-ITEM
               END-IF
               PERFORM APPLY-MOVE
               PERFORM READ-MOVE
           END-PERFORM
           IF WS-PREV-ITEM NOT = SPACES
               PERFORM PRINT-ITEM
           END-IF
           MOVE WS-ITEMS    TO TOT-ITEMS
           MOVE WS-SHORT    TO TOT-SHORT
           MOVE WS-REJECTED TO TOT-REJECTED
           DISPLAY WS-TOTAL-LINE
           STOP RUN.

       READ-MOVE.
           ACCEPT WS-IN-REC
           IF IN-ITEM = 'END'
               SET END-OF-INPUT TO TRUE
           END-IF.

       START-ITEM.
           MOVE IN-ITEM TO WS-PREV-ITEM
           MOVE ZERO TO WS-RECEIVED WS-ISSUED WS-ADJUSTED WS-ON-HAND.

       APPLY-MOVE.
           EVALUATE IN-TYPE
               WHEN 'R'
                   ADD IN-QTY TO WS-RECEIVED
                   ADD IN-QTY TO WS-ON-HAND
               WHEN 'I'
                   ADD IN-QTY TO WS-ISSUED
                   SUBTRACT IN-QTY FROM WS-ON-HAND
               WHEN 'A'
                   ADD IN-QTY TO WS-ADJUSTED
                   ADD IN-QTY TO WS-ON-HAND
               WHEN OTHER
                   ADD 1 TO WS-REJECTED
                   MOVE WS-IN-REC TO REJ-REC
                   DISPLAY WS-REJECT-LINE
           END-EVALUATE.

       PRINT-ITEM.
           ADD 1 TO WS-ITEMS
           MOVE WS-PREV-ITEM TO OUT-ITEM
           MOVE WS-RECEIVED  TO OUT-RECEIVED
           MOVE WS-ISSUED    TO OUT-ISSUED
           MOVE WS-ADJUSTED  TO OUT-ADJUSTED
           MOVE WS-ON-HAND   TO OUT-ON-HAND
           IF WS-ON-HAND < 0
               MOVE 'SHORT' TO OUT-FLAG
               ADD 1 TO WS-SHORT
           ELSE
               MOVE SPACES TO OUT-FLAG
           END-IF
           DISPLAY WS-ITEM-LINE.
