       IDENTIFICATION DIVISION.
       PROGRAM-ID. PAYROLL.
      *----------------------------------------------------------------
      * Weekly gross pay. Reads one fixed-width employee record per
      * line until a line that holds only END. Hours above 40 are paid
      * at 1.5 times the hourly rate. Prints one line per employee and
      * a total line.
      *
      * Input record (30 chars):
      *   1-20  name
      *  21-25  hours, 9(3)V99  e.g. 04550 = 45.50
      *  26-30  rate,  9(3)V99  e.g. 02575 = 25.75
      *----------------------------------------------------------------
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-IN-REC.
           05  IN-NAME             PIC X(20).
           05  IN-HOURS            PIC 9(3)V99.
           05  IN-RATE             PIC 9(3)V99.
       01  WS-EOF                  PIC X       VALUE 'N'.
       01  WS-REG-HOURS            PIC 9(3)V99.
       01  WS-OT-HOURS             PIC 9(3)V99.
       01  WS-GROSS                PIC 9(6)V99.
       01  WS-TOTAL                PIC 9(7)V99 VALUE ZERO.
       01  WS-COUNT                PIC 9(4)    VALUE ZERO.
       01  WS-OUT-LINE.
           05  OUT-NAME            PIC X(20).
           05  FILLER              PIC X(2)    VALUE SPACES.
           05  OUT-HOURS           PIC ZZ9.99.
           05  FILLER              PIC X(2)    VALUE SPACES.
           05  OUT-GROSS           PIC ZZZ,ZZ9.99.
       01  WS-TOTAL-LINE.
           05  FILLER              PIC X(10)   VALUE 'EMPLOYEES '.
           05  OUT-COUNT           PIC ZZZ9.
           05  FILLER              PIC X(8)    VALUE SPACES.
           05  FILLER              PIC X(6)    VALUE 'TOTAL '.
           05  OUT-TOTAL           PIC Z,ZZZ,ZZ9.99.

       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM READ-EMPLOYEE
           PERFORM UNTIL WS-EOF = 'Y'
               PERFORM CALC-PAY
               PERFORM PRINT-LINE
               PERFORM READ-EMPLOYEE
           END-PERFORM
           MOVE WS-COUNT TO OUT-COUNT
           MOVE WS-TOTAL TO OUT-TOTAL
           DISPLAY WS-TOTAL-LINE
           STOP RUN.

       READ-EMPLOYEE.
           ACCEPT WS-IN-REC
           IF IN-NAME = 'END'
               MOVE 'Y' TO WS-EOF
           END-IF.

       CALC-PAY.
           IF IN-HOURS > 40
               MOVE 40 TO WS-REG-HOURS
               SUBTRACT 40 FROM IN-HOURS GIVING WS-OT-HOURS
           ELSE
               MOVE IN-HOURS TO WS-REG-HOURS
               MOVE ZERO TO WS-OT-HOURS
           END-IF
           COMPUTE WS-GROSS ROUNDED =
                   WS-REG-HOURS * IN-RATE
                 + WS-OT-HOURS * IN-RATE * 1.5
           ADD WS-GROSS TO WS-TOTAL
           ADD 1 TO WS-COUNT.

       PRINT-LINE.
           MOVE IN-NAME  TO OUT-NAME
           MOVE IN-HOURS TO OUT-HOURS
           MOVE WS-GROSS TO OUT-GROSS
           DISPLAY WS-OUT-LINE.
