       IDENTIFICATION DIVISION.
       PROGRAM-ID. LOANS.
      *----------------------------------------------------------------
      * One loan account, kept in packed decimal (COMP-3) fields. Each
      * input line is a loan (L, adds), a payment (P, subtracts) or a
      * month of interest (I): 1.25 % of the balance, ROUNDED, also on
      * a negative balance. Other types are ignored but counted. Each
      * line shows the amount and the new balance; the end shows the
      * COMP-3 fields themselves. The balance shares its record with
      * the report line, which is displayed on its own. Values too big
      * for a field lose their high-order digits, as COBOL drops them.
      *
      * Input record (10 chars):
      *   1     type: L, P, I; END ends the input
      *   2-10  amount, 9(7)V99  e.g. 000100000 = 1000.00
      *----------------------------------------------------------------
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  IN-REC.
           05  IN-TYPE             PIC X.
               88  IS-LOAN                     VALUE 'L'.
               88  IS-PAYMENT                  VALUE 'P'.
               88  IS-INTEREST                 VALUE 'I'.
               88  IS-END                      VALUE 'E'.
           05  IN-AMOUNT           PIC 9(7)V99.
       01  WS-STATE.
           05  WS-BALANCE          PIC S9(7)V99 COMP-3 VALUE ZERO.
           05  WS-OUT.
               10  OUT-TYPE        PIC X(8).
               10  OUT-AMT         PIC -Z,ZZZ,ZZ9.99.
               10  FILLER          PIC X       VALUE SPACE.
               10  OUT-BAL         PIC -Z,ZZZ,ZZ9.99.
       01  WS-INTEREST             PIC S9(5)V99 COMP-3.
       01  WS-TOTAL-INT            PIC S9(5)V99 COMP-3 VALUE ZERO.
       01  WS-COUNT                PIC 9(4)     COMP-3 VALUE ZERO.

       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM READ-LINE
           PERFORM UNTIL IS-END
               PERFORM POST-LINE
               PERFORM READ-LINE
           END-PERFORM
           PERFORM FINISH
           STOP RUN.

       READ-LINE.
           ACCEPT IN-REC.

       POST-LINE.
           EVALUATE TRUE
               WHEN IS-LOAN
                   ADD IN-AMOUNT TO WS-BALANCE
                   MOVE 'LOAN'      TO OUT-TYPE
                   MOVE IN-AMOUNT   TO OUT-AMT
               WHEN IS-PAYMENT
                   SUBTRACT IN-AMOUNT FROM WS-BALANCE
                   MOVE 'PAYMENT'   TO OUT-TYPE
                   MOVE IN-AMOUNT   TO OUT-AMT
               WHEN IS-INTEREST
                   COMPUTE WS-INTEREST ROUNDED = WS-BALANCE * 0.0125
                   ADD WS-INTEREST TO WS-BALANCE
                   ADD WS-INTEREST TO WS-TOTAL-INT
                   MOVE 'INTEREST'  TO OUT-TYPE
                   MOVE WS-INTEREST TO OUT-AMT
               WHEN OTHER
                   MOVE 'IGNORED'   TO OUT-TYPE
                   MOVE ZERO        TO OUT-AMT
           END-EVALUATE
           ADD 1 TO WS-COUNT
           MOVE WS-BALANCE TO OUT-BAL
           DISPLAY WS-OUT.

       FINISH.
           DISPLAY 'BALANCE  ' WS-BALANCE
           DISPLAY 'INTEREST ' WS-TOTAL-INT
           DISPLAY 'LINES    ' WS-COUNT.
