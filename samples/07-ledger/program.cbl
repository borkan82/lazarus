       IDENTIFICATION DIVISION.
       PROGRAM-ID. LEDGER.
      *----------------------------------------------------------------
      * A ledger of mixed records. The body of each record is read
      * through one of three layouts that REDEFINE it, chosen by the
      * record type:
      *   S  sale:    quantity 9(3), unit price 9(5)V99   -> adds
      *   R  refund:  amount 9(7)V99, reason code X(4)    -> subtracts
      *   D  date:    YYYYMMDD                            -> sets the date
      * Any other type is skipped. The end is a line starting with END,
      * read through a fourth layout of the whole record.
      * WS-DATE is a number REDEFINED as year, month and day: the date
      * is shown as DD/MM/YYYY, and at the end the day is set to 01
      * through the parts, which changes the number too. An amount
      * over 9(7)V99 loses its high-order digits, as COBOL drops them.
      *
      * Input record (14 chars):
      *   1     record type
      *   2-14  body, laid out by the type
      *----------------------------------------------------------------
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  TRAN-REC.
           05  TRAN-TYPE           PIC X.
               88  IS-SALE                     VALUE 'S'.
               88  IS-REFUND                   VALUE 'R'.
               88  IS-DATE                     VALUE 'D'.
           05  TRAN-BODY           PIC X(13).
           05  SALE-BODY REDEFINES TRAN-BODY.
               10  SALE-QTY        PIC 9(3).
               10  SALE-PRICE      PIC 9(5)V99.
               10  FILLER          PIC X(3).
           05  REFUND-BODY REDEFINES TRAN-BODY.
               10  REFUND-AMT      PIC 9(7)V99.
               10  REFUND-REASON   PIC X(4).
           05  DATE-BODY REDEFINES TRAN-BODY.
               10  TRAN-DATE       PIC 9(8).
               10  FILLER          PIC X(5).
       01  TRAN-END REDEFINES TRAN-REC.
           05  END-MARK            PIC X(3).
           05  FILLER              PIC X(11).
       01  WS-EOF                  PIC X       VALUE 'N'.
           88  END-OF-INPUT                    VALUE 'Y'.
       01  WS-DATE                 PIC 9(8)    VALUE ZERO.
       01  WS-DATE-PARTS REDEFINES WS-DATE.
           05  WS-YYYY             PIC 9(4).
           05  WS-MM               PIC 99.
           05  WS-DD               PIC 99.
       01  WS-AMOUNT               PIC 9(7)V99.
       01  WS-BALANCE              PIC S9(8)V99 VALUE ZERO.
       01  WS-OUT-LINE.
           05  OUT-LABEL           PIC X(8).
           05  OUT-AMOUNT          PIC -Z,ZZZ,ZZ9.99.
           05  FILLER              PIC X       VALUE SPACE.
           05  OUT-NOTE            PIC X(10).

       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM READ-LINE
           PERFORM UNTIL END-OF-INPUT
               PERFORM POST-LINE
               PERFORM READ-LINE
           END-PERFORM
           PERFORM PRINT-END
           STOP RUN.

       READ-LINE.
           ACCEPT TRAN-REC
           IF END-MARK = 'END'
               SET END-OF-INPUT TO TRUE
           END-IF.

       POST-LINE.
           EVALUATE TRUE
               WHEN IS-SALE
                   COMPUTE WS-AMOUNT = SALE-QTY * SALE-PRICE
                   ADD WS-AMOUNT TO WS-BALANCE
                   MOVE 'SALE'        TO OUT-LABEL
                   MOVE WS-AMOUNT     TO OUT-AMOUNT
                   MOVE SPACES        TO OUT-NOTE
                   DISPLAY WS-OUT-LINE
               WHEN IS-REFUND
                   SUBTRACT REFUND-AMT FROM WS-BALANCE
                   MOVE 'REFUND'      TO OUT-LABEL
                   MOVE REFUND-AMT    TO OUT-AMOUNT
                   MOVE REFUND-REASON TO OUT-NOTE
                   DISPLAY WS-OUT-LINE
               WHEN IS-DATE
                   MOVE TRAN-DATE TO WS-DATE
                   DISPLAY 'DATE    ' WS-DD '/' WS-MM '/' WS-YYYY
               WHEN OTHER
                   DISPLAY 'SKIP    ' TRAN-TYPE
           END-EVALUATE.

       PRINT-END.
           MOVE 'BALANCE'  TO OUT-LABEL
           MOVE WS-BALANCE TO OUT-AMOUNT
           MOVE SPACES     TO OUT-NOTE
           DISPLAY WS-OUT-LINE
           MOVE 1 TO WS-DD
           DISPLAY 'FROM    ' WS-DATE.
